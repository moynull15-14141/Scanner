# SCANER Native Host
Register separately per browser (replace EXTENSION_ID after loading unpacked):
- Chrome: HKCU\Software\Google\Chrome\NativeMessagingHosts\com.scaner.host
  default value = full path to com.scaner.host.json (path field -> scaner-host.bat,
  allowed_origins -> chrome-extension://EXTENSION_ID/)
- Edge: HKCU\Software\Microsoft\Edge\NativeMessagingHosts\com.scaner.host
  (same manifest with the Edge extension ID)
Scoped token: create in SCANER (extension:preview, extension:confirm, 1h),
store only in the local token file the host reads; revoke in SCANER to disable.
