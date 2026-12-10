; Mail Cleaner installer (NSIS 3). Build with installer/build.sh.
;
; Pages: Welcome (says whether this is a new install, an update, a reinstall or going back a version)
;        -> AI model (checks the graphics card, memory, free space and models already downloaded, then
;           recommends one) -> Components -> Folder -> Install -> Finish.
Unicode true
ManifestDPIAware true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "Sections.nsh"
!include "nsDialogs.nsh"
!include "WordFunc.nsh"          ; ${VersionCompare}

!define APP      "Mail Cleaner"
!define VERSION  "1.1.0"
!define PUBLISHER "Friday"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\MailCleaner"
!define RUNKEY   "Software\Microsoft\Windows\CurrentVersion\Run"
!define PS       '"$WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass'
!define HELPER   '${PS} -File "$INSTDIR\setup-helper.ps1"'
!define DETECT_INI "$TEMP\mailcleaner-detect.ini"
!define DEFAULT_MODEL "qwen2.5:7b"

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

Var OldVer       ; version already installed ("" if none)
Var UpdateKind   ; "" new install | update | same | newer | prerelease
Var SelModel     ; model chosen on the AI page ("" = don't download one now)
Var Detected     ; "1" once the PC check has run
Var ModelCount

!define MUI_ICON "icon.ico"
!define MUI_UNICON "icon.ico"
!define MUI_ABORTWARNING
!define MUI_COMPONENTSPAGE_SMALLDESC
!define MUI_WELCOMEPAGE_TITLE "Install ${APP} ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "Mail Cleaner checks your Gmail and Hotmail with a local AI model on this computer. It quarantines ads and files mail with your own filters.$\r$\n$\r$\nNext, Setup checks your graphics card and free space and suggests an AI model that fits.$\r$\n$\r$\nIf you used the earlier command-line Mail Cleaner in C:\mail-cleaner, your mailboxes, passwords and history are imported automatically.$\r$\n$\r$\nSetup needs an internet connection to download Python packages and the AI model."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW WelcomeShow
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Start Mail Cleaner now"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp
!define MUI_FINISHPAGE_TEXT "Mail Cleaner shows up as an envelope icon by the clock. Right-click it to pause, switch the GPU off, or open the dashboard.$\r$\n$\r$\nTo open it on your phone: in the dashboard go to Settings > Phone and other computers and scan the QR code. The address is also listed in the details above."

!insertmacro MUI_PAGE_WELCOME
Page custom AIPage AIPageLeave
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

; ---------------------------------------------------------------- welcome: new install, update or reinstall
Function WelcomeShow
  ${If} $UpdateKind == "update"
    ${NSD_SetText} $mui.WelcomePage.Title "Update ${APP} to ${VERSION}"
    ${NSD_SetText} $mui.WelcomePage.Text "Mail Cleaner $OldVer is installed on this computer. Setup updates it to ${VERSION}.$\r$\n$\r$\nYour mailboxes, passwords, filters, settings and history are kept. Mail Cleaner is stopped while it updates and can start again when Setup finishes.$\r$\n$\r$\nNext, you can keep your current AI model or pick another one."
  ${ElseIf} $UpdateKind == "same"
    ${NSD_SetText} $mui.WelcomePage.Title "Reinstall ${APP} ${VERSION}"
    ${NSD_SetText} $mui.WelcomePage.Text "Mail Cleaner ${VERSION} is already installed. Continuing reinstalls it, which fixes missing or damaged files.$\r$\n$\r$\nYour mailboxes, passwords, filters, settings and history are kept."
  ${ElseIf} $UpdateKind == "prerelease"
    ${NSD_SetText} $mui.WelcomePage.Title "Update ${APP} to ${VERSION}"
    ${NSD_SetText} $mui.WelcomePage.Text "You have a pre-release build of Mail Cleaner ($OldVer). Setup replaces it with the release version ${VERSION}.$\r$\n$\r$\nYour mailboxes, passwords, filters, settings and history are kept."
  ${ElseIf} $UpdateKind == "newer"
    ${NSD_SetText} $mui.WelcomePage.Title "Go back to ${APP} ${VERSION}?"
    ${NSD_SetText} $mui.WelcomePage.Text "Mail Cleaner $OldVer is installed, which is newer than this Setup (${VERSION}).$\r$\n$\r$\nContinuing installs the older version. Your mailboxes, passwords, filters and history are kept, but features added after ${VERSION} won't be there. To stay on $OldVer, click Cancel."
  ${EndIf}
FunctionEnd

; ---------------------------------------------------------------- AI model page
; The PC check runs once (it takes a few seconds), in setup-helper.ps1 -Step detect, which writes DETECT_INI.
Function RunDetect
  Banner::show "Checking your graphics card, memory and free space..."
  InitPluginsDir
  File "/oname=$PLUGINSDIR\setup-helper.ps1" "setup-helper.ps1"
  Delete "${DETECT_INI}"
  nsExec::Exec '${PS} -File "$PLUGINSDIR\setup-helper.ps1" -Step detect -InstallDir "$INSTDIR"'
  Pop $0
  Banner::destroy
  ReadINIStr $ModelCount "${DETECT_INI}" "system" "count"
  ${If} $ModelCount == ""
    ; The check couldn't run: offer the standard choices without hardware advice.
    WriteINIStr "${DETECT_INI}" "system" "summary" "Setup couldn't check this computer's graphics card. qwen2.5:7b works well on most PCs; pick a smaller one for an older PC without a gaming graphics card."
    WriteINIStr "${DETECT_INI}" "system" "default" "${DEFAULT_MODEL}"
    WriteINIStr "${DETECT_INI}" "system" "count" "4"
    WriteINIStr "${DETECT_INI}" "m1" "name" "qwen2.5:1.5b"
    WriteINIStr "${DETECT_INI}" "m1" "title" "qwen2.5:1.5b  (1 GB)"
    WriteINIStr "${DETECT_INI}" "m1" "desc" "Fastest. Least accurate."
    WriteINIStr "${DETECT_INI}" "m2" "name" "qwen2.5:3b"
    WriteINIStr "${DETECT_INI}" "m2" "title" "qwen2.5:3b  (1.9 GB)"
    WriteINIStr "${DETECT_INI}" "m2" "desc" "Fast. Good without a gaming GPU."
    WriteINIStr "${DETECT_INI}" "m3" "name" "qwen2.5:7b"
    WriteINIStr "${DETECT_INI}" "m3" "title" "qwen2.5:7b  (4.7 GB)"
    WriteINIStr "${DETECT_INI}" "m3" "desc" "Very good. The default."
    WriteINIStr "${DETECT_INI}" "m4" "name" "qwen2.5:14b"
    WriteINIStr "${DETECT_INI}" "m4" "title" "qwen2.5:14b  (9 GB)"
    WriteINIStr "${DETECT_INI}" "m4" "desc" "Most accurate. Wants a 12 GB GPU."
    StrCpy $ModelCount 4
  ${EndIf}
  ReadINIStr $SelModel "${DETECT_INI}" "system" "default"
  ${If} $SelModel == ""
    StrCpy $SelModel "${DEFAULT_MODEL}"
  ${EndIf}
  StrCpy $Detected "1"
FunctionEnd

Function AIPage
  ${If} $Detected != "1"
    Call RunDetect
  ${EndIf}
  !insertmacro MUI_HEADER_TEXT "Choose the AI model" "The model reads your mail on this computer. Setup checked what fits."
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}

  ReadINIStr $1 "${DETECT_INI}" "system" "summary"
  ${NSD_CreateLabel} 0 0 100% 20u "$1"
  Pop $0

  ; One row per model: a radio button with the name and size, and a short description beside it.
  StrCpy $R9 1                  ; row
  StrCpy $R8 24                 ; y position (dialog units)
  ${DoWhile} $R9 <= $ModelCount
    ReadINIStr $2 "${DETECT_INI}" "m$R9" "name"
    ReadINIStr $3 "${DETECT_INI}" "m$R9" "title"
    ReadINIStr $4 "${DETECT_INI}" "m$R9" "desc"
    ReadINIStr $5 "${DETECT_INI}" "m$R9" "fits"
    ${NSD_CreateRadioButton} 4u $R8u 112u 11u "$3"
    Pop $6
    nsDialogs::SetUserData $6 "$2"
    ${NSD_OnClick} $6 OnModelClick
    ${If} $R9 == 1
      ${NSD_AddStyle} $6 ${WS_GROUP}
    ${EndIf}
    ${If} $5 == "0"
      EnableWindow $6 0
    ${ElseIf} $2 == $SelModel
      ${NSD_Check} $6
    ${EndIf}
    IntOp $7 $R8 + 1
    ${NSD_CreateLabel} 120u $7u 180u 11u "$4"
    Pop $0
    IntOp $R9 $R9 + 1
    IntOp $R8 $R8 + 13
  ${Loop}

  ${NSD_CreateRadioButton} 4u $R8u 100% 11u "Don't download a model now (pick one later in Settings > AI)"
  Pop $6
  nsDialogs::SetUserData $6 ""
  ${NSD_OnClick} $6 OnModelClick
  ${If} $SelModel == ""
    ${NSD_Check} $6
  ${EndIf}

  IntOp $R8 $R8 + 16
  ${NSD_CreateLabel} 0 $R8u 100% 20u "Bigger models sort mail more accurately but take longer per email. Models marked downloaded are ready, with nothing to download. You can switch at any time in Settings."
  Pop $0
  nsDialogs::Show
FunctionEnd

Function OnModelClick
  Pop $0
  nsDialogs::GetUserData $0
  Pop $SelModel
FunctionEnd


; ---------------------------------------------------------------- sections
Section "Mail Cleaner (required)" SecMain
  SectionIn RO
  AddSize 450000                ; Python packages, about 450 MB
  SetShellVarContext all
  DetailPrint "Stopping any running copy..."
  SetOutPath "$INSTDIR"
  File "setup-helper.ps1"
  File "updater.ps1"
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

  DetailPrint "Setting up in-app updates..."
  nsExec::ExecToLog '${HELPER} -Step updater -InstallDir "$INSTDIR"'
  Pop $0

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
  WriteRegDWORD HKLM "${UNINSTKEY}" "LanAccess" 1  ; remembered for updates
SectionEnd

Section "Install Ollama if it's missing" SecOllama
  DetailPrint "Checking for Ollama..."
  nsExec::ExecToLog '${HELPER} -Step ollama -InstallDir "$INSTDIR"'
  Pop $0
SectionEnd

Section "-AI model" SecModel  ; hidden: the model picked on the AI model page
  ${If} $SelModel != ""
    DetailPrint "Getting the AI model $SelModel ready..."
    nsExec::ExecToLog '${HELPER} -Step model -Model "$SelModel" -InstallDir "$INSTDIR"'
    Pop $0
    nsExec::ExecToLog '${HELPER} -Step setmodel -Model "$SelModel" -InstallDir "$INSTDIR"'
    Pop $0
  ${Else}
    DetailPrint "No AI model downloaded now. Pick one in Settings > AI."
  ${EndIf}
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
    WriteRegDWORD HKLM "${UNINSTKEY}" "LanAccess" 0
  ${EndIf}
SectionEnd

Function AIPageLeave
  ; Ollama already installed: no need to offer installing it.
  ReadINIStr $0 "${DETECT_INI}" "system" "ollama"
  ${If} $0 == "1"
    SectionSetText ${SecOllama} "Ollama (already installed)"
    SectionSetFlags ${SecOllama} ${SF_RO}
  ${EndIf}
FunctionEnd

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Mail Cleaner needs 64-bit Windows."
    Abort
  ${EndIf}
  SetRegView 64

  ; Already installed? Compare versions for the welcome page. Builds numbered 2.x were pre-releases made
  ; before the public 1.0.0, so they count as older.
  StrCpy $UpdateKind ""
  ReadRegStr $OldVer HKLM "${UNINSTKEY}" "DisplayVersion"
  ${If} $OldVer != ""
    ${VersionCompare} "$OldVer" "${VERSION}" $R0
    StrCpy $R1 $OldVer 2
    ${If} $R0 == 0
      StrCpy $UpdateKind "same"
    ${ElseIf} $R0 == 2
      StrCpy $UpdateKind "update"
    ${ElseIf} $R1 == "2."
      StrCpy $UpdateKind "prerelease"
    ${Else}
      StrCpy $UpdateKind "newer"
    ${EndIf}
  ${EndIf}

  ; Updating: start from the choices made last time (in-app updates run Setup silently, so this is what
  ; keeps a phone-access, startup or desktop-shortcut choice from being reset).
  ${If} $OldVer != ""
    ClearErrors
    ReadRegDWORD $R2 HKLM "${UNINSTKEY}" "LanAccess"
    ${IfNot} ${Errors}
    ${AndIf} $R2 == 0
      !insertmacro UnselectSection ${SecLan}
    ${EndIf}
    ReadRegStr $R2 HKCU "${RUNKEY}" "${APP}"
    ${If} $R2 == ""
      !insertmacro UnselectSection ${SecStartup}
    ${EndIf}
    SetShellVarContext all
    ${IfNot} ${FileExists} "$DESKTOP\${APP}.lnk"
      !insertmacro UnselectSection ${SecDesktop}
    ${EndIf}
  ${EndIf}

  ; A silent install (/S) skips the pages: an update keeps the model in use, a new install gets the default one.
  ${If} $OldVer != ""
    StrCpy $SelModel ""
  ${Else}
    StrCpy $SelModel "${DEFAULT_MODEL}"
  ${EndIf}
  StrCpy $Detected ""

  ; Only offer the import when a setup from the earlier command-line version exists
  ${IfNot} ${FileExists} "C:\mail-cleaner\mail-cleaner\config.toml"
  ${AndIfNot} ${FileExists} "C:\mail-cleaner\config.toml"
    SectionSetFlags ${SecImport} ${SF_RO}
    SectionSetText ${SecImport} ""
  ${EndIf}
FunctionEnd

Function .onGUIEnd
  Delete "${DETECT_INI}"
FunctionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain} "The app, its Python packages and the Start menu shortcut."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecLan} "Lets your phone and other computers on your home network open the dashboard (opens port 8765 in Windows Firewall, private networks only). Untick to allow only this computer."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "A Mail Cleaner icon on the desktop."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecStartup} "Start Mail Cleaner in the tray whenever you sign in to Windows."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecOllama} "Installs Ollama, which runs the AI model, using winget."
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
    nsExec::ExecToLog '${HELPER} -Step removeupdater'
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
  Delete "$INSTDIR\updater.ps1"
  Delete "$INSTDIR\icon.ico"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKLM "${UNINSTKEY}"

  MessageBox MB_YESNO|MB_ICONQUESTION "Keep your Mail Cleaner settings and history?$\r$\n$\r$\nChoose Yes if you might install it again. Your mailboxes, filters and passwords would come back.$\r$\nChoose No to delete them from this computer." /SD IDYES IDYES keepData
    RMDir /r "$APPDATA\Mail Cleaner"  ; ProgramData (shell context is "all")
  keepData:
SectionEnd
