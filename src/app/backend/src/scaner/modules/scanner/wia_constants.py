"""Windows Image Acquisition property and constant identifiers.

Named here rather than spelled as bare numbers at the call site, because
the previous adapter wrote ``props("6146").Value = 1`` for colour and 1 is
not colour -- it is WIA_DATA_DITHER, a one-bit dithered bitmap. A request
for a colour scan produced the lowest-fidelity mode the standard defines.
Numbers that carry meaning belong behind names that state the meaning.

Identifiers follow the Windows SDK (wiadef.h). Values are the WIA 2.0
constants and are stable across Windows versions.
"""

# --- Item properties (the scanning surface) -------------------------------
IPS_CUR_INTENT = "6146"          # WIA_IPS_CUR_INTENT
IPS_XRES = "6147"                # WIA_IPS_XRES, horizontal DPI
IPS_YRES = "6148"                # WIA_IPS_YRES, vertical DPI
IPS_XPOS = "6149"                # WIA_IPS_XPOS, left edge in pixels
IPS_YPOS = "6150"                # WIA_IPS_YPOS, top edge in pixels
IPS_XEXTENT = "6151"             # WIA_IPS_XEXTENT, width in pixels
IPS_YEXTENT = "6152"             # WIA_IPS_YEXTENT, height in pixels
IPA_DATATYPE = "4103"            # WIA_IPA_DATATYPE
IPA_DEPTH = "4104"               # WIA_IPA_DEPTH, bits per pixel
IPA_FORMAT = "4106"              # WIA_IPA_FORMAT
IPA_TYMED = "4108"               # WIA_IPA_TYMED
IPA_PIXELS_PER_LINE = "4112"     # WIA_IPA_PIXELS_PER_LINE
IPA_NUMBER_OF_LINES = "4113"     # WIA_IPA_NUMBER_OF_LINES

# --- Device properties (the scanner itself) -------------------------------
DPS_HORIZONTAL_BED_SIZE = "3074"     # thousandths of an inch
DPS_VERTICAL_BED_SIZE = "3075"
DPS_HORIZONTAL_SHEET_FEED_SIZE = "3076"
DPS_VERTICAL_SHEET_FEED_SIZE = "3077"
DPS_DOCUMENT_HANDLING_CAPABILITIES = "3086"
DPS_DOCUMENT_HANDLING_STATUS = "3087"
DPS_DOCUMENT_HANDLING_SELECT = "3088"
DPS_PAGES = "3096"
DPS_SHEET_FEEDER_REGISTRATION = "3078"

# --- WIA_IPA_DATATYPE values ----------------------------------------------
# The whole reason this file exists. 1 is not colour.
DATA_THRESHOLD = 0               # WIA_DATA_THRESHOLD, 1 bit, hard threshold
DATA_DITHER = 1                  # WIA_DATA_DITHER, 1 bit, dithered
DATA_GRAYSCALE = 2               # WIA_DATA_GRAYSCALE, 8 bit
DATA_COLOR = 3                   # WIA_DATA_COLOR, 24 bit

COLOR_MODE_TO_DATATYPE = {
    "color": DATA_COLOR,
    "grayscale": DATA_GRAYSCALE,
    "blackwhite": DATA_THRESHOLD,
}
DATATYPE_TO_COLOR_MODE = {
    DATA_COLOR: "color",
    DATA_GRAYSCALE: "grayscale",
    DATA_THRESHOLD: "blackwhite",
    DATA_DITHER: "blackwhite_dithered",
}

# --- WIA_DPS_DOCUMENT_HANDLING_SELECT / _CAPABILITIES bit flags -----------
FEEDER = 0x001
FLATBED = 0x002
DUPLEX = 0x004
FRONT_FIRST = 0x008
BACK_FIRST = 0x010
FRONT_ONLY = 0x020
BACK_ONLY = 0x040
NEXT_PAGE = 0x080
PREFEED = 0x100
AUTO_ADVANCE = 0x200

# --- WIA_DPS_DOCUMENT_HANDLING_STATUS bit flags ---------------------------
FEED_READY = 0x001
FLAT_READY = 0x002
DUP_READY = 0x004
FLAT_COVER_UP = 0x008
PATH_COVER_UP = 0x010
PAPER_JAM = 0x020

# --- Device type ----------------------------------------------------------
DEVICE_TYPE_SCANNER = 1          # WiaDeviceType.ScannerDeviceType

# --- Transfer format GUIDs -------------------------------------------------
FORMAT_BMP = "{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}"
FORMAT_PNG = "{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}"
FORMAT_JPEG = "{B96B3CAE-0728-11D3-9D7B-0000F81EF32E}"
FORMAT_TIFF = "{B96B3CB1-0728-11D3-9D7B-0000F81EF32E}"

FORMAT_NAMES = {
    FORMAT_BMP: "bmp",
    FORMAT_PNG: "png",
    FORMAT_JPEG: "jpeg",
    FORMAT_TIFF: "tiff",
}

#: Preference order for transfer. PNG and JPEG first because the document
#: pipeline already accepts them, so the bytes the device produced can be
#: stored as the immutable original without re-encoding. BMP is last: it is
#: what the old adapter always asked for, and it is the one format that
#: guarantees a conversion step before storage.
FORMAT_PREFERENCE = (FORMAT_PNG, FORMAT_JPEG, FORMAT_TIFF, FORMAT_BMP)

# --- Paper sizes, in thousandths of an inch --------------------------------
#: A4 and Legal are defined in millimetres and inches respectively; both are
#: converted here once so no call site repeats the arithmetic.
PAPER_SIZES_THOU = {
    "A4": (8268, 11693),        # 210 x 297 mm
    "Letter": (8500, 11000),    # 8.5 x 11 in
    "Legal": (8500, 14000),     # 8.5 x 14 in
}

# --- HRESULTs worth naming -------------------------------------------------
#: Mapped to stable application codes so the API can explain a failure
#: instead of surfacing a raw COM number. WIA_ERROR_* from wiadef.h.
WIA_ERROR_GENERAL_ERROR = -2145320959        # 0x80210001
WIA_ERROR_PAPER_JAM = -2145320958            # 0x80210002
WIA_ERROR_PAPER_EMPTY = -2145320957          # 0x80210003
WIA_ERROR_PAPER_PROBLEM = -2145320956        # 0x80210004
WIA_ERROR_OFFLINE = -2145320955              # 0x80210005
WIA_ERROR_BUSY = -2145320954                 # 0x80210006
WIA_ERROR_WARMING_UP = -2145320953           # 0x80210007
WIA_ERROR_USER_INTERVENTION = -2145320952    # 0x80210008
WIA_ERROR_ITEM_DELETED = -2145320951         # 0x80210009
WIA_ERROR_DEVICE_COMMUNICATION = -2145320950  # 0x8021000A
WIA_ERROR_INVALID_COMMAND = -2145320949      # 0x8021000B
WIA_ERROR_INCORRECT_HARDWARE_SETTING = -2145320948  # 0x8021000C
WIA_ERROR_DEVICE_LOCKED = -2145320947        # 0x8021000D
WIA_ERROR_EXCEPTION_IN_DRIVER = -2145320946  # 0x8021000E
WIA_ERROR_INVALID_DRIVER_RESPONSE = -2145320945  # 0x8021000F
WIA_S_NO_DEVICE_AVAILABLE = -2145320939      # 0x80210015

CO_E_NOTINITIALIZED = -2147221008            # 0x800401F0
CO_E_CLASSSTRING = -2147221005               # 0x800401F3
REGDB_E_CLASSNOTREG = -2147221164            # 0x80040154
RPC_E_SERVERFAULT = -2147417851              # 0x80010105
RPC_E_DISCONNECTED = -2147417848             # 0x80010108
E_ACCESSDENIED = -2147024891                 # 0x80070005

#: HRESULT -> (http status, application code, operator-facing sentence).
#: Anything not listed here becomes scanner.device_error, which is honest
#: rather than a guess about a code we have not seen.
HRESULT_MAP = {
    WIA_ERROR_PAPER_JAM: (
        409, "scanner.paper_jam", "The scanner reports a paper jam."),
    WIA_ERROR_PAPER_EMPTY: (
        409, "scanner.paper_empty",
        "The document feeder is empty. Load pages and try again."),
    WIA_ERROR_PAPER_PROBLEM: (
        409, "scanner.paper_problem",
        "The scanner reports a problem with the paper."),
    WIA_ERROR_OFFLINE: (
        503, "scanner.offline",
        "The scanner is offline. Check that it is powered on and connected."),
    WIA_ERROR_BUSY: (
        409, "scanner.busy",
        "The scanner is busy with another job."),
    WIA_ERROR_WARMING_UP: (
        503, "scanner.warming_up", "The scanner is still warming up."),
    WIA_ERROR_USER_INTERVENTION: (
        409, "scanner.user_intervention",
        "The scanner needs attention at the device."),
    WIA_ERROR_ITEM_DELETED: (
        410, "scanner.item_deleted",
        "The scanning surface is no longer available on this device."),
    WIA_ERROR_DEVICE_COMMUNICATION: (
        503, "scanner.communication_failed",
        "Windows could not communicate with the scanner."),
    WIA_ERROR_INCORRECT_HARDWARE_SETTING: (
        422, "scanner.incorrect_hardware_setting",
        "The scanner rejected one of the requested settings."),
    WIA_ERROR_DEVICE_LOCKED: (
        409, "scanner.device_locked",
        "The scanner is locked by another application."),
    WIA_ERROR_EXCEPTION_IN_DRIVER: (
        502, "scanner.driver_error",
        "The scanner driver reported an internal error."),
    WIA_ERROR_INVALID_DRIVER_RESPONSE: (
        502, "scanner.invalid_driver_response",
        "The scanner driver returned a response Windows could not read."),
    WIA_S_NO_DEVICE_AVAILABLE: (
        404, "scanner.no_device_available",
        "Windows reports no scanner available."),
    REGDB_E_CLASSNOTREG: (
        503, "scanner.wia_unavailable",
        "Windows Image Acquisition is not registered on this machine."),
    CO_E_NOTINITIALIZED: (
        500, "scanner.com_not_initialised",
        "COM was not initialised on the thread that asked for the scanner."),
    CO_E_CLASSSTRING: (
        503, "scanner.wia_unavailable",
        "Windows Image Acquisition is not available on this machine."),
    RPC_E_SERVERFAULT: (
        503, "scanner.wia_service_fault",
        "The Windows Image Acquisition service faulted."),
    RPC_E_DISCONNECTED: (
        503, "scanner.wia_service_stopped",
        "The Windows Image Acquisition service is not running."),
    E_ACCESSDENIED: (
        403, "scanner.access_denied",
        "Windows denied access to the scanner."),
}
