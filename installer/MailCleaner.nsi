; Mail Cleaner installer (NSIS 3). Build with installer/build.sh.
Unicode true
ManifestDPIAware true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "Sections.nsh"

!define APP      "Mail Cleaner"
!define VERSION  "1.0.0"
!define PUBLISHER "Friday"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MailCleaner"
!define RUNKEY   "Software\Microsoft\Windows\CurrentVersion\Run"
!define HELPER   '"$WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\setup-helper.ps1"'

Name "${APP}"
OutFile "..\dist\Mail Cleaner Setup ${VERSION}.exe"
InstallDir "$PROGRAMFILES64\${APP}"
InstallDirRegKey HKLM "${UNINSTKEY}" "InstallLocation"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
BrandingText "${APP} ${VERSION}"
ShowInstDetails show
ShowUninstDetails show

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "FileDescription" "${APP} installer"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "CompanyName" "${PUBLISHER}"
VIAddVersionKey "LegalCopyright" "${PUBLISHER}"

!define MUI_ICON "icon.ico"
!define MUI_UNICON "icon.ico"
!define MUI_ABORTWARNING
!define MUI_COMPONENTSPAGE_SMALLDESC
!define MUI_WELCOMEPAGE_TITLE "Install ${APP} ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "Mail Cleaner checks your Gmail and Hotmail with a local AI model on this computer. It quarantines ads and files mail with your own filters.$\r$\n$\r$\nIf you used the earlier command-line Mail Cleaner in C:\mail-cleaner, your mailboxes, passwords and history are imported automatically.$\r$\n$\r$\nSetup needs an internet connection to download Python packages and, if chosen, the AI model."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Start Mail Cleaner now"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp
!define MUI_FINISHPAGE_TEXT "Mail Cleaner shows up as an envelope icon by the clock. Right-click it to pause, switch the GPU off, or open the dashboard.$\r$\n$\r$\nTo open it on your phone: in the dashboard go to Settings > Phone and other computers and scan the QR code. The address is also listed in the details above."

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"


Function LaunchApp
  Exec '"$INSTDIR\.venv\Scripts\pythonw.exe" -m mailcleaner tray'
FunctionEnd

Section "Mail Cleaner (required)" SecMain
  SectionIn RO
  SetShellVarContext all
  DetailPrint "Stopping any running copy..."
  SetOutPath "$INSTDIR"
  File "setup-helper.ps1"
  File "icon.ico"
  nsExec::ExecToLog '${HELPER} -Step stop'
  Pop $0

  RMDir /r "$INSTDIR\app"
  SetOutPath "$INSTDIR\app"
  File /r "..\build\app\*.*"

  DetailPrint "Setting up Python and Mail Cleaner's packages..."
  nsExec::ExecToLog '${HELPER} -Step python -InstallDir "$INSTDIR"'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "Setup couldn't finish installing Python packages (code $0). See the details above, fix the problem, and run Setup again."
    Abort
  ${EndIf}

  SetOutPath "$INSTDIR"
  CreateShortcut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\.venv\Scripts\pythonw.exe" "-m mailcleaner tray" "$INSTDIR\icon.ico" 0 SW_SHOWNORMAL "" "Start Mail Cleaner"

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKLM "${UNINSTKEY}" "DisplayName" "${APP}"
  WriteRegStr HKLM "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${UNINSTKEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKLM "${UNINSTKEY}" "DisplayIcon" "$INSTDIR\icon.ico"
  WriteRegStr HKLM "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINSTKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKLM "${UNINSTKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKLM "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINSTKEY}" "NoRepair" 1
  WriteRegDWORD HKLM "${UNINSTKEY}" "EstimatedSize" 120000
SectionEnd

Section "Desktop shortcut" SecDesktop
  SetShellVarContext all
  CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\.venv\Scripts\pythonw.exe" "-m mailcleaner tray" "$INSTDIR\icon.ico" 0 SW_SHOWNORMAL "" "Start Mail Cleaner"
SectionEnd

Section "Start when I sign in" SecStartup
  WriteRegStr HKCU "${RUNKEY}" "${APP}" '"$INSTDIR\.venv\Scripts\pythonw.exe" -m mailcleaner tray'
SectionEnd

Section "Phone and other computers on my network" SecLan
  DetailPrint "Allowing other devices on your network..."
  nsExec::ExecToLog '${HELPER} -Step network -Allow 1 -InstallDir "$INSTDIR"'
  Pop $0
SectionEnd

Section "Install Ollama if it's missing" SecOllama
  DetailPrint "Checking for Ollama..."
  nsExec::ExecToLog '${HELPER} -Step ollama -InstallDir "$INSTDIR"'
  Pop $0
SectionEnd

Section "Download the AI model (about 4.7 GB)" SecModel
  DetailPrint "Checking the AI model..."
  nsExec::ExecToLog '${HELPER} -Step model -InstallDir "$INSTDIR"'
  Pop $0
SectionEnd

Section "Import my existing setup from C:\mail-cleaner" SecImport
  DetailPrint "Looking for your existing setup..."
  nsExec::ExecToLog '${HELPER} -Step import -InstallDir "$INSTDIR"'
  Pop $0
SectionEnd

Section "-network off"  ; hidden: runs when the network box is unticked, closing anything an older version opened
  ${IfNot} ${SectionIsSelected} ${SecLan}
    nsExec::ExecToLog '${HELPER} -Step network -Allow 0 -InstallDir "$INSTDIR"'
    Pop $0
  ${EndIf}
SectionEnd

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Mail Cleaner needs 64-bit Windows."
    Abort
  ${EndIf}
  SetRegView 64
  ; Only offer the import when a v1 setup exists
  ${IfNot} ${FileExists} "C:\mail-cleaner\mail-cleaner\config.toml"
  ${AndIfNot} ${FileExists} "C:\mail-cleaner\config.toml"
    SectionSetFlags ${SecImport} ${SF_RO}
    SectionSetText ${SecImport} ""
  ${EndIf}
FunctionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain} "The app, its Python packages and the Start menu shortcut."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecLan} "Lets your phone and other computers on your home network open the dashboard (opens port 8765 in Windows Firewall, private networks only). Untick to allow only this computer."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "A Mail Cleaner icon on the desktop."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecStartup} "Start Mail Cleaner in the tray whenever you sign in to Windows."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecOllama} "Installs Ollama, which runs the AI model, using winget."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecModel} "Downloads qwen2.5:7b if it isn't already on this computer."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecImport} "Brings over your Gmail app password, Hotmail sign-in, settings and history from the earlier command-line Mail Cleaner."
!insertmacro MUI_FUNCTION_DESCRIPTION_END

; ---------------------------------------------------------------- uninstall
Function un.onInit
  SetRegView 64
FunctionEnd

Section "Uninstall"
  SetShellVarContext all
  ; Warn before stranding mail in Quarantine
  ${If} ${FileExists} "$INSTDIR\.venv\Scripts\python.exe"
    nsExec::ExecToStack '"$INSTDIR\.venv\Scripts\python.exe" -m mailcleaner quarantine-count'
    Pop $0
    Pop $1
    ${If} $0 == 0
    ${AndIf} $1 != ""
    ${AndIf} $1 != "0$\r$\n"
    ${AndIf} $1 != "0$\n"
      MessageBox MB_YESNOCANCEL|MB_ICONEXCLAMATION "Some email is still in Quarantine ($1).$\r$\n$\r$\nYes: stop here and open Mail Cleaner so you can use Release all first.$\r$\nNo: uninstall anyway. The mail stays in your Quarantine folders.$\r$\nCancel: don't uninstall." /SD IDNO IDYES openApp IDNO carryOn
      Abort
      openApp:
        Exec '"$INSTDIR\.venv\Scripts\pythonw.exe" -m mailcleaner tray'
        Abort
      carryOn:
    ${EndIf}
  ${EndIf}

  ${If} ${FileExists} "$INSTDIR\setup-helper.ps1"
    nsExec::ExecToLog '${HELPER} -Step stop'
    Pop $0
  ${EndIf}
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="Mail Cleaner dashboard"'
  Pop $0
  DeleteRegValue HKCU "${RUNKEY}" "${APP}"
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\.venv"
  Delete "$INSTDIR\setup-helper.ps1"
  Delete "$INSTDIR\icon.ico"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKLM "${UNINSTKEY}"

  MessageBox MB_YESNO|MB_ICONQUESTION "Keep your Mail Cleaner settings and history?$\r$\n$\r$\nChoose Yes if you might install it again. Your mailboxes, filters and passwords would come back.$\r$\nChoose No to delete them from this computer." /SD IDYES IDYES keepData
    RMDir /r "$APPDATA\Mail Cleaner"  ; ProgramData (shell context is "all")
  keepData:
SectionEnd
