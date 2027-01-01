"""The shared scanner adapter interface (REC-07 section 5.1).

One interface, two implementations: a synthetic adapter for development and
a real Windows Image Acquisition adapter. Everything above this module --
the router, the acquisition job, the device workspace -- talks to the
interface and cannot tell which implementation answered, except through the
``hardware`` flag, which is the one thing it must always be able to tell.

Three rules this module exists to enforce:

1. A device identifier is resolved to *that* device or the request fails.
   The previous adapter enumerated devices with one identifier scheme and
   acquired with another, so a discovered scanner could not be selected at
   all (F-SCAN-001), and acquisition connected to ``scanners[0]`` whatever
   was asked for (F-SCAN-002).

2. Requested settings and applied settings are different things. A driver
   may accept, clamp or ignore any of them. Both are recorded, and a
   setting the device does not support is refused in the operator's sight
   rather than stored as though it had been applied (F-SCAN-004).

3. The format the device produced is determined from the bytes, not from
   the filename we intended to give it (F-SCAN-003).
"""
from __future__ import annotations

import io
import sys
import threading
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from scaner.core.errors import ApiError

from . import wia_constants as wia

#: Resolutions the product offers where a device supports them (section 5.3).
OFFERED_DPI = (150, 200, 300, 600)
#: Colour modes the product offers. "blackwhite" is a one-bit threshold scan.
OFFERED_COLOR_MODES = ("color", "grayscale", "blackwhite")
OFFERED_PAPER_SIZES = tuple(wia.PAPER_SIZES_THOU)
OFFERED_SOURCES = ("flatbed", "adf")

#: File signatures, for deciding what the device actually produced rather
#: than trusting the format we asked it for.
SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png", "png"),
    (b"\xff\xd8\xff", "image/jpeg", ".jpg", "jpeg"),
    (b"BM", "image/bmp", ".bmp", "bmp"),
    (b"II*\x00", "image/tiff", ".tif", "tiff"),
    (b"MM\x00*", "image/tiff", ".tif", "tiff"),
)


def identify_bytes(data: bytes) -> tuple[str, str, str]:
    """Return (mime, extension, format name) from the bytes themselves.

    Raises rather than guessing. An unrecognised transfer is a failure to
    report, not a file to store under a plausible-looking name.
    """
    for magic, mime, ext, name in SIGNATURES:
        if data.startswith(magic):
            return mime, ext, name
    raise ApiError(502, "scanner.unrecognised_format",
                   "The scanner returned data in an unrecognised format")


@dataclass(frozen=True)
class Device:
    """A selectable acquisition source."""

    device_id: str          # stable, adapter-scoped, e.g. "wia:{6BDD1FC6-...}"
    name: str
    adapter: str            # "synthetic" | "wia"
    hardware: bool          # False for the synthetic adapter, always
    connection: str         # "synthetic" | "usb" | "network" | "unknown"
    status: str             # see STATUSES below
    detail: str = ""

    def as_dict(self) -> dict:
        return {"device_id": self.device_id, "name": self.name,
                "adapter": self.adapter, "hardware": self.hardware,
                "connection": self.connection, "status": self.status,
                "detail": self.detail}


#: The measured states section 8 asks the diagnostics panel to show. There
#: is deliberately no "healthy": every value here is something observed.
STATUSES = ("connected", "available", "busy", "offline", "unsupported",
            "not_configured", "permission_required", "environment_blocked",
            "hardware_unverified")


@dataclass(frozen=True)
class Capabilities:
    resolutions_dpi: tuple[int, ...]
    color_modes: tuple[str, ...]
    paper_sizes: tuple[str, ...]
    sources: tuple[str, ...]
    duplex: bool
    max_pages: int | None
    #: True only when these values were read from the device. A synthetic
    #: adapter's capabilities are declared; a real device's are measured.
    measured: bool
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"resolutions_dpi": list(self.resolutions_dpi),
                "color_modes": list(self.color_modes),
                "paper_sizes": list(self.paper_sizes),
                "sources": list(self.sources), "duplex": self.duplex,
                "max_pages": self.max_pages, "measured": self.measured,
                "notes": list(self.notes)}


@dataclass(frozen=True)
class Settings:
    dpi: int = 300
    color_mode: str = "color"
    paper_size: str = "A4"
    source: str = "flatbed"
    duplex: bool = False
    pages: int = 1

    def as_dict(self) -> dict:
        return {"dpi": self.dpi, "color_mode": self.color_mode,
                "paper_size": self.paper_size, "source": self.source,
                "duplex": self.duplex, "pages": self.pages}


@dataclass
class Page:
    page_no: int
    data: bytes
    mime_type: str
    extension: str
    device_format: str
    width: int | None = None
    height: int | None = None

    def summary(self) -> dict:
        """Everything about the page except the page. Never the bytes."""
        return {"page_no": self.page_no, "bytes": len(self.data),
                "mime_type": self.mime_type, "extension": self.extension,
                "device_format": self.device_format,
                "width": self.width, "height": self.height}


@dataclass
class Acquisition:
    """The outcome of one acquisition, complete or not."""

    pages: list[Page] = field(default_factory=list)
    requested: dict = field(default_factory=dict)
    applied: dict = field(default_factory=dict)
    cancelled: bool = False
    #: Set when the device produced some pages and then stopped. Section 5.4
    #: calls this partial-result handling; the pages already transferred are
    #: real and are kept.
    partial_reason: str | None = None


class UnsupportedSetting(ApiError):
    """A requested setting the selected device does not offer.

    A 422 with the exact list, because section 5.3 requires that an
    unsupported setting be visibly rejected rather than quietly dropped or
    recorded as applied.
    """

    def __init__(self, rejected: list[dict]):
        detail = "; ".join(
            f"{r['setting']}={r['requested']!r} ({r['reason']})"
            for r in rejected)
        super().__init__(422, "scanner.unsupported_setting",
                         f"The selected device does not support: {detail}")
        self.rejected = rejected


def check_settings(settings: Settings, caps: Capabilities) -> list[dict]:
    """Return the requested settings this device cannot honour."""
    rejected: list[dict] = []

    def reject(name, value, reason):
        rejected.append({"setting": name, "requested": value,
                         "reason": reason})

    if settings.dpi not in caps.resolutions_dpi:
        reject("dpi", settings.dpi,
               "supported: " + ", ".join(str(d) for d in caps.resolutions_dpi))
    if settings.color_mode not in caps.color_modes:
        reject("color_mode", settings.color_mode,
               "supported: " + ", ".join(caps.color_modes))
    if settings.paper_size not in caps.paper_sizes:
        reject("paper_size", settings.paper_size,
               "supported: " + ", ".join(caps.paper_sizes))
    if settings.source not in caps.sources:
        reject("source", settings.source,
               "supported: " + ", ".join(caps.sources))
    if settings.duplex and not caps.duplex:
        reject("duplex", True, "this device does not report duplex support")
    if settings.duplex and settings.source != "adf":
        reject("duplex", True, "duplex requires the document feeder")
    if settings.pages < 1:
        reject("pages", settings.pages, "at least one page is required")
    elif caps.max_pages is not None and settings.pages > caps.max_pages:
        reject("pages", settings.pages,
               f"this device reports a maximum of {caps.max_pages}")
    elif settings.pages > 1 and settings.source == "flatbed":
        reject("pages", settings.pages,
               "multi-page acquisition requires the document feeder")
    return rejected


# ---------------------------------------------------------------------------
# Synthetic adapter
# ---------------------------------------------------------------------------

class SyntheticAdapter:
    """A scanner that does not exist, and says so in every answer.

    Section 5.1 requires the synthetic adapter to stay strictly
    distinguishable from real hardware. It is, in four places: ``adapter``
    is "synthetic", ``hardware`` is False, the device status is
    ``hardware_unverified``, and every page it produces carries the words
    SYNTHETIC SCAN across the top of the image.
    """

    name = "synthetic"
    DEVICE_ID = "synthetic:development"

    CAPS = Capabilities(
        resolutions_dpi=OFFERED_DPI,
        color_modes=OFFERED_COLOR_MODES,
        paper_sizes=OFFERED_PAPER_SIZES,
        sources=OFFERED_SOURCES,
        duplex=True,
        max_pages=20,
        measured=False,
        notes=("Synthetic development device. These capabilities are "
               "declared by SCANER, not measured from hardware.",))

    def discover(self) -> list[Device]:
        return [Device(device_id=self.DEVICE_ID,
                       name="Synthetic Scanner (development only)",
                       adapter="synthetic", hardware=False,
                       connection="synthetic", status="hardware_unverified",
                       detail="Produces generated pages. Not a scanner.")]

    def capabilities(self, device_id: str) -> Capabilities:
        if device_id != self.DEVICE_ID:
            raise ApiError(404, "scanner.device_not_found",
                           "No such synthetic device")
        return self.CAPS

    def acquire(self, device_id: str, settings: Settings, *, emit=None,
                cancelled=None) -> Acquisition:
        caps = self.capabilities(device_id)
        rejected = check_settings(settings, caps)
        if rejected:
            raise UnsupportedSetting(rejected)

        width_thou, height_thou = wia.PAPER_SIZES_THOU[settings.paper_size]
        width = max(1, width_thou * settings.dpi // 1000)
        height = max(1, height_thou * settings.dpi // 1000)
        # A 600 dpi A4 page is 4961 x 7016, about 104 megapixels in colour,
        # which the document service rejects as a pixel bomb and which no
        # test needs. Generated pages are capped; a real device is not.
        scale = max(1, max(width, height) // 2000 + 1)
        width, height = width // scale, height // scale

        result = Acquisition(requested=settings.as_dict())
        for index in range(1, settings.pages + 1):
            if cancelled is not None and cancelled():
                result.cancelled = True
                result.partial_reason = "cancelled_by_operator"
                break
            mode = {"color": "RGB", "grayscale": "L",
                    "blackwhite": "1"}[settings.color_mode]
            image = Image.new(mode, (width, height),
                              255 if mode != "RGB" else "white")
            draw = ImageDraw.Draw(image)
            draw.text((40, 40), "SYNTHETIC SCAN -- NOT A REAL DOCUMENT",
                      fill=0 if mode != "RGB" else "black")
            draw.text((40, 70),
                      f"page {index} of {settings.pages} / {settings.dpi}dpi "
                      f"/ {settings.color_mode} / {settings.paper_size} "
                      f"/ {settings.source}"
                      + (" / duplex" if settings.duplex else ""),
                      fill=0 if mode != "RGB" else "black")
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            data = buffer.getvalue()
            mime, ext, fmt = identify_bytes(data)
            page = Page(page_no=index, data=data, mime_type=mime,
                        extension=ext, device_format=fmt,
                        width=image.width, height=image.height)
            result.pages.append(page)
            if emit is not None:
                emit(page)
        # The synthetic device applies exactly what was asked of it. Saying
        # so explicitly keeps the requested/applied distinction visible even
        # where the two happen to agree.
        result.applied = dict(settings.as_dict(),
                              applied_by="synthetic adapter (declared)")
        return result


# ---------------------------------------------------------------------------
# Windows Image Acquisition adapter
# ---------------------------------------------------------------------------

def require_storable_transfer_format(fmt: str) -> None:
    """Raise unless the vault can store what the device is about to send.

    The vault accepts JPEG, PNG, PDF and ZIP. WIA's fourth format, BMP, it
    does not, and a device that publishes only BMP is a real configuration:
    REC-07 measured one and recorded the consequence. This is the check that
    has to happen before Transfer, not after it.
    """
    if (fmt or "").upper() == wia.FORMAT_BMP.upper():
        raise ApiError(
            422, "scanner.format_not_storable",
            "This scanner offers only BMP, which SCANER's document store "
            "does not accept.",
            "Nothing has been scanned: the job was refused before any page "
            "was fed, so no page has been lost. Set the scanner's driver to "
            "produce JPEG, PNG or TIFF, or use a device that does.")


def _com_error_to_api(exc) -> ApiError:
    """Translate a COM failure into a stable application error.

    F-SCAN-006: device discovery could raise straight out of the router as
    an unhandled 500, because only ApiError was caught and a COM failure is
    not an ApiError. Every entry point into WIA now passes through here.
    """
    hresult = None
    args = getattr(exc, "args", ()) or ()
    if args and isinstance(args[0], int):
        hresult = args[0]
    # pywintypes.com_error carries the driver's own HRESULT in the nested
    # excepinfo tuple, which is where a WIA_ERROR_* actually turns up.
    if len(args) >= 3 and isinstance(args[2], tuple) and len(args[2]) >= 6:
        nested = args[2][5]
        if isinstance(nested, int):
            hresult = nested
    if hresult is not None:
        # COM hands these back as signed or unsigned depending on the path.
        if hresult > 0x7FFFFFFF:
            hresult -= 0x100000000
        mapped = wia.HRESULT_MAP.get(hresult)
        if mapped is not None:
            status, code, message = mapped
            return ApiError(status, code, message)
        return ApiError(502, "scanner.device_error",
                        f"The scanner reported an error (HRESULT 0x"
                        f"{hresult & 0xFFFFFFFF:08X}).")
    return ApiError(502, "scanner.device_error",
                    "The scanner reported an error Windows did not identify.")


class WiaAdapter:
    """Real acquisition through Windows Image Acquisition.

    Every property read is defensive: a WIA driver is free to omit any
    optional property, and asking for one it does not publish raises. A
    missing property means "this device does not tell us", which is
    recorded as such, never as a capability the device happens not to deny.
    """

    name = "wia"
    PREFIX = "wia:"

    # -- plumbing ----------------------------------------------------------

    def available(self) -> tuple[bool, str]:
        """Can this machine talk to WIA at all? Never raises."""
        if sys.platform != "win32":
            return False, "WIA is a Windows interface; this is not Windows."
        try:
            import win32com.client  # noqa: F401
        except ImportError:
            return False, "pywin32 is not installed in this environment."
        try:
            self._manager()
        except ApiError as exc:
            return False, exc.title
        return True, ""

    #: COM apartments are per-thread, and so is initialisation.
    _com_ready = threading.local()

    def _ensure_com(self) -> None:
        """Initialise COM on this thread, once.

        Section 5.4 moves acquisition off the HTTP worker and onto the job
        worker thread, and a thread that has never called CoInitialize
        cannot create a COM object: every call returns CO_E_NOTINITIALIZED
        (0x800401F0). The old adapter ran inside the request thread, which
        Starlette's portal had already initialised, so nothing revealed
        this until acquisition moved -- and a test suite calling the adapter
        directly from pytest's own thread hits it immediately.
        """
        if getattr(self._com_ready, "done", False):
            return
        try:
            import pythoncom
        except ImportError:
            # pywin32 absent is reported by the caller's own import.
            self._com_ready.done = True
            return
        try:
            pythoncom.CoInitialize()
        except Exception:
            # Already initialised on this thread, possibly in another
            # apartment model. Either way COM is usable here.
            pass
        self._com_ready.done = True

    def _manager(self):
        if sys.platform != "win32":
            raise ApiError(501, "scanner.windows_required",
                           "WIA acquisition requires Windows")
        try:
            import win32com.client
        except ImportError as exc:
            raise ApiError(501, "scanner.pywin32_required",
                           "pywin32 is required for WIA acquisition") from exc
        self._ensure_com()
        try:
            return win32com.client.Dispatch("WIA.DeviceManager")
        except Exception as exc:  # COM, not ApiError
            raise _com_error_to_api(exc) from exc

    @staticmethod
    def _prop(collection, key, default=None):
        """Read one WIA property, or the default if the device omits it."""
        try:
            return collection(key).Value
        except Exception:
            return default

    @staticmethod
    def _prop_range(collection, key):
        """Return (min, max, step) for a property, or None."""
        try:
            prop = collection(key)
            if not prop.IsRange:
                return None
            return int(prop.SubTypeMin), int(prop.SubTypeMax), \
                int(prop.SubTypeStep or 1)
        except Exception:
            return None

    @staticmethod
    def _prop_values(collection, key):
        """Return the device's enumerated legal values, or None."""
        try:
            prop = collection(key)
            if prop.IsRange:
                return None
            values = prop.SubTypeValues
            return [int(values.Item(i)) for i in range(1, values.Count + 1)]
        except Exception:
            return None

    def _resolve(self, device_id: str):
        """Find the DeviceInfo for this identifier, or fail. Never the first.

        F-SCAN-002. The selected device is the selected device; if it has
        gone away between discovery and acquisition that is a 404 the
        operator can act on, not an invitation to scan from something else.
        """
        if not device_id.startswith(self.PREFIX):
            raise ApiError(404, "scanner.device_not_found",
                           "Not a WIA device identifier")
        wanted = device_id[len(self.PREFIX):]
        manager = self._manager()
        try:
            infos = list(manager.DeviceInfos)
        except Exception as exc:
            raise _com_error_to_api(exc) from exc
        for info in infos:
            try:
                if int(info.Type) != wia.DEVICE_TYPE_SCANNER:
                    continue
                if str(info.DeviceID) == wanted:
                    return info
            except Exception as exc:
                raise _com_error_to_api(exc) from exc
        raise ApiError(404, "scanner.device_not_found",
                       "That scanner is no longer connected. Refresh the "
                       "device list and select it again.")

    def _connect(self, info):
        try:
            return info.Connect()
        except Exception as exc:
            raise _com_error_to_api(exc) from exc

    @staticmethod
    def _surface(device):
        """The item to scan from. Index 1 is the convention, not a promise."""
        try:
            count = int(device.Items.Count)
        except Exception as exc:
            raise _com_error_to_api(exc) from exc
        if count < 1:
            raise ApiError(409, "scanner.no_scanning_surface",
                           "The scanner exposes no scanning surface.")
        try:
            return device.Items[1]
        except Exception as exc:
            raise _com_error_to_api(exc) from exc

    # -- discovery ---------------------------------------------------------

    def discover(self) -> list[Device]:
        manager = self._manager()
        try:
            infos = list(manager.DeviceInfos)
        except Exception as exc:
            raise _com_error_to_api(exc) from exc

        found: list[Device] = []
        for info in infos:
            try:
                if int(info.Type) != wia.DEVICE_TYPE_SCANNER:
                    continue
                device_id = str(info.DeviceID)
                props = info.Properties
                name = self._prop(props, "Name") or device_id
                port = str(self._prop(props, "Port") or "")
                description = str(self._prop(props, "Description") or "")
            except Exception as exc:
                raise _com_error_to_api(exc) from exc
            lowered = port.lower()
            if "ip_" in lowered or "wsd" in lowered or "net" in lowered:
                connection = "network"
            elif "usb" in lowered or lowered.startswith("\\\\.\\usb"):
                connection = "usb"
            else:
                connection = "unknown"
            found.append(Device(
                device_id=self.PREFIX + device_id, name=str(name),
                adapter="wia", hardware=True, connection=connection,
                status="available", detail=description))
        return found

    # -- capabilities ------------------------------------------------------

    def capabilities(self, device_id: str) -> Capabilities:
        info = self._resolve(device_id)
        device = self._connect(info)
        item = self._surface(device)
        notes: list[str] = []

        values = self._prop_values(item.Properties, wia.IPS_XRES)
        span = self._prop_range(item.Properties, wia.IPS_XRES)
        if values:
            resolutions = tuple(d for d in OFFERED_DPI if d in values)
            if not resolutions:
                notes.append(
                    "The device offers only " +
                    ", ".join(str(v) for v in sorted(values)) +
                    " dpi, none of which SCANER offers.")
        elif span:
            low, high, step = span
            resolutions = tuple(
                d for d in OFFERED_DPI
                if low <= d <= high and (d - low) % max(step, 1) == 0)
            notes.append(f"Resolution reported as a range {low}-{high} "
                         f"step {step}.")
        else:
            resolutions = ()
            notes.append("The device does not publish its resolutions; "
                         "none can be offered without guessing.")

        datatypes = self._prop_values(item.Properties, wia.IPA_DATATYPE)
        if datatypes:
            color_modes = tuple(
                mode for mode in OFFERED_COLOR_MODES
                if wia.COLOR_MODE_TO_DATATYPE[mode] in datatypes)
        else:
            color_modes = ()
            notes.append("The device does not publish its colour modes.")

        handling = self._prop(device.Properties,
                              wia.DPS_DOCUMENT_HANDLING_CAPABILITIES)
        sources: list[str] = []
        duplex = False
        if handling is None:
            notes.append("The device does not publish document-handling "
                         "capabilities; flatbed is assumed because it has a "
                         "scanning surface, and the feeder is not offered.")
            sources = ["flatbed"]
        else:
            handling = int(handling)
            if handling & wia.FLATBED:
                sources.append("flatbed")
            if handling & wia.FEEDER:
                sources.append("adf")
            duplex = bool(handling & wia.DUPLEX)
            if not sources:
                notes.append("The device reports neither a flatbed nor a "
                             "feeder.")

        bed_x = self._prop(device.Properties, wia.DPS_HORIZONTAL_BED_SIZE)
        bed_y = self._prop(device.Properties, wia.DPS_VERTICAL_BED_SIZE)
        feed_x = self._prop(device.Properties,
                            wia.DPS_HORIZONTAL_SHEET_FEED_SIZE)
        feed_y = self._prop(device.Properties,
                            wia.DPS_VERTICAL_SHEET_FEED_SIZE)
        widest = max(int(v) for v in (bed_x, feed_x, 0) if v is not None)
        tallest = max(int(v) for v in (bed_y, feed_y, 0) if v is not None)
        if widest and tallest:
            paper_sizes = tuple(
                size for size, (w, h) in wia.PAPER_SIZES_THOU.items()
                if w <= widest and h <= tallest)
            if not paper_sizes:
                notes.append(f"The largest area the device reports is "
                             f"{widest / 1000:.1f} x {tallest / 1000:.1f} in, "
                             f"smaller than any size SCANER offers.")
        else:
            paper_sizes = ()
            notes.append("The device does not publish its scanning area, so "
                         "no paper size can be applied with confidence.")

        max_pages = self._prop(device.Properties, wia.DPS_PAGES)
        if max_pages is not None:
            try:
                max_pages = int(max_pages) or None
            except (TypeError, ValueError):
                max_pages = None

        return Capabilities(
            resolutions_dpi=resolutions, color_modes=color_modes,
            paper_sizes=paper_sizes, sources=tuple(sources), duplex=duplex,
            max_pages=max_pages, measured=True, notes=tuple(notes))

    # -- acquisition -------------------------------------------------------

    def _choose_format(self, item) -> str:
        """Ask for a format the document pipeline already accepts.

        WIA publishes formats as GUID strings, so the integer helpers above
        cannot read them; this goes to the property directly. The old
        adapter always asked for BMP, which the document service rejects as
        an unsupported type -- so the real acquisition path could not have
        stored a page even once it reached storage (part of F-SCAN-003).
        """
        try:
            prop = item.Properties(wia.IPA_FORMAT)
            if not prop.IsRange:
                values = prop.SubTypeValues
                offered = {str(values.Item(i)).upper()
                           for i in range(1, values.Count + 1)}
                for candidate in wia.FORMAT_PREFERENCE:
                    if candidate.upper() in offered:
                        return candidate
        except Exception:
            pass
        published = self._prop(item.Properties, wia.IPA_FORMAT)
        if published:
            return str(published)
        # Nothing published: BMP is the one format every WIA driver must
        # implement, so it is the safe fallback -- and the bytes are
        # identified after transfer regardless of what we asked for.
        return wia.FORMAT_BMP

    def acquire(self, device_id: str, settings: Settings, *, emit=None,
                cancelled=None) -> Acquisition:
        info = self._resolve(device_id)
        device = self._connect(info)
        item = self._surface(device)

        caps = self.capabilities(device_id)
        rejected = check_settings(settings, caps)
        if rejected:
            raise UnsupportedSetting(rejected)

        result = Acquisition(requested=settings.as_dict())
        props = item.Properties

        def write(key, value):
            try:
                props(key).Value = value
                return True
            except Exception:
                return False

        wrote = {
            "dpi": write(wia.IPS_XRES, settings.dpi)
            and write(wia.IPS_YRES, settings.dpi),
            "color_mode": write(
                wia.IPA_DATATYPE,
                wia.COLOR_MODE_TO_DATATYPE[settings.color_mode]),
        }

        width_thou, height_thou = wia.PAPER_SIZES_THOU[settings.paper_size]
        wrote["paper_size"] = (
            write(wia.IPS_XPOS, 0) and write(wia.IPS_YPOS, 0)
            and write(wia.IPS_XEXTENT, width_thou * settings.dpi // 1000)
            and write(wia.IPS_YEXTENT, height_thou * settings.dpi // 1000))

        select = wia.FEEDER if settings.source == "adf" else wia.FLATBED
        if settings.duplex:
            select |= wia.DUPLEX
        try:
            device.Properties(wia.DPS_DOCUMENT_HANDLING_SELECT).Value = select
            wrote["source"] = True
            wrote["duplex"] = True
        except Exception:
            wrote["source"] = False
            wrote["duplex"] = False
        if settings.source == "adf" and settings.pages > 1:
            try:
                device.Properties(wia.DPS_PAGES).Value = settings.pages
                wrote["pages"] = True
            except Exception:
                wrote["pages"] = False

        # Read back what the driver actually holds now. This is the whole
        # point of F-SCAN-004: the request is what we asked for, this is
        # what the device agreed to, and they are recorded separately.
        applied_datatype = self._prop(props, wia.IPA_DATATYPE)
        applied_handling = self._prop(device.Properties,
                                      wia.DPS_DOCUMENT_HANDLING_SELECT)
        applied = {
            "dpi": self._prop(props, wia.IPS_XRES),
            "dpi_vertical": self._prop(props, wia.IPS_YRES),
            "color_mode": ("unreported" if applied_datatype is None else
                           wia.DATATYPE_TO_COLOR_MODE.get(
                               int(applied_datatype), "unreported")),
            "width_px": self._prop(props, wia.IPS_XEXTENT),
            "height_px": self._prop(props, wia.IPS_YEXTENT),
            "bit_depth": self._prop(props, wia.IPA_DEPTH),
            "source": ("adf" if applied_handling is not None
                       and int(applied_handling) & wia.FEEDER
                       else "flatbed" if applied_handling is not None
                       else "unreported"),
            "duplex": (bool(int(applied_handling) & wia.DUPLEX)
                       if applied_handling is not None else "unreported"),
            "settings_device_accepted": {k: v for k, v in wrote.items()},
            "applied_by": "device driver (read back after writing)",
        }
        result.applied = applied

        fmt = self._choose_format(item)
        result.applied["transfer_format_requested"] = \
            wia.FORMAT_NAMES.get(fmt, fmt)

        # Refuse before the paper moves (REC-08 section 16).
        #
        # A device that publishes only BMP used to scan the whole stack and
        # then fail at storage with document.unsupported_type -- after the
        # pages had physically fed through, which on an ADF cannot be undone
        # by retrying. The operator lost the scan and the paper had moved.
        #
        # The brief allows either a safe conversion that preserves the
        # original acquisition bytes, or a refusal before acquisition. This
        # refuses. Converting would mean either discarding the original
        # bytes, which breaks the immutable-original rule the whole vault is
        # built on, or storing the BMP as well -- and accepting BMP into the
        # vault is a parser and storage decision for the documents module,
        # with its own image-bomb and decoder surface to validate. Neither
        # belongs in a scanner adapter.
        require_storable_transfer_format(fmt)

        for index in range(1, settings.pages + 1):
            if cancelled is not None and cancelled():
                result.cancelled = True
                result.partial_reason = "cancelled_by_operator"
                break
            try:
                image = item.Transfer(fmt)
            except Exception as exc:
                api = _com_error_to_api(exc)
                # Pages already transferred are real pages. Section 5.4 asks
                # for partial-result handling, which means keeping them and
                # saying why the rest are missing -- not discarding the lot.
                if result.pages:
                    result.partial_reason = api.code
                    break
                raise api from exc
            try:
                data = bytes(image.FileData.BinaryData)
            except Exception as exc:
                raise _com_error_to_api(exc) from exc
            mime, ext, fmt_name = identify_bytes(data)
            width = height = None
            try:
                with Image.open(io.BytesIO(data)) as probe:
                    width, height = probe.size
            except Exception:
                pass
            page = Page(page_no=index, data=data, mime_type=mime,
                        extension=ext, device_format=fmt_name,
                        width=width, height=height)
            result.pages.append(page)
            if emit is not None:
                emit(page)
            # An ADF run ends when the feeder runs dry, which the driver
            # reports as paper_empty on the next transfer. Asking the status
            # first avoids turning a normal end-of-stack into an error.
            if settings.source == "adf" and index < settings.pages:
                status = self._prop(device.Properties,
                                    wia.DPS_DOCUMENT_HANDLING_STATUS)
                if status is not None and not (int(status) & wia.FEED_READY):
                    result.partial_reason = "feeder_empty"
                    break
        return result


# ---------------------------------------------------------------------------
# TWAIN
# ---------------------------------------------------------------------------

class TwainAdapter:
    """Not implemented, and reported as not implemented (section 5.6).

    TWAIN needs a DSM (TWAINDSM.dll) that Windows does not ship, plus a
    per-architecture source manager and a real TWAIN data source to test
    against. None of that is present here and none is within REC-07's
    approved dependency scope, so this adapter exists to give the honest
    answer rather than to leave the boundary ambiguous.

    What a real implementation would need is in deliverable 02.
    """

    name = "twain"

    def available(self) -> tuple[bool, str]:
        return False, ("TWAIN is not implemented. It requires a TWAIN Data "
                       "Source Manager and a physical TWAIN source to "
                       "verify against; neither is available in this "
                       "environment.")

    def discover(self) -> list[Device]:
        return []

    def capabilities(self, device_id: str) -> Capabilities:
        raise ApiError(501, "scanner.twain_not_implemented",
                       "TWAIN acquisition is not implemented")

    def acquire(self, device_id: str, settings: Settings, *, emit=None,
                cancelled=None) -> Acquisition:
        raise ApiError(501, "scanner.twain_not_implemented",
                       "TWAIN acquisition is not implemented")


SYNTHETIC = SyntheticAdapter()
WIA = WiaAdapter()
TWAIN = TwainAdapter()

ADAPTERS = {"synthetic": SYNTHETIC, "wia": WIA, "twain": TWAIN}


def adapter_for(device_id: str):
    """Pick the adapter that owns this identifier.

    F-SCAN-001: discovery published ``wia:<DeviceID>`` while acquisition
    looked the whole string up in a dictionary keyed by adapter name, so a
    discovered scanner was never selectable. Routing is now by prefix, and
    the identifier discovery hands out is the identifier acquisition takes.
    """
    if ":" not in device_id:
        raise ApiError(404, "scanner.device_not_found",
                       "Unknown device identifier. Refresh the device list.")
    prefix = device_id.split(":", 1)[0]
    adapter = ADAPTERS.get(prefix)
    if adapter is None:
        raise ApiError(404, "scanner.device_not_found",
                       f"No adapter handles '{prefix}' devices.")
    return adapter
