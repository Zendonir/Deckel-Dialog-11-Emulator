; Windows setup of the Dialog 11 emulator (NSIS 3), built by build.py.
; For the current user, without administrator rights:
;   program  %LOCALAPPDATA%\Programs\Dialog 11 Emulator   (with its own Python)
;   data     %LOCALAPPDATA%\Dialog 11 Emulator            (stays at an update)
; Silent: /S, /DESKTOP=0 without the icon on the desktop, /COM=1 with the COM port (asks for administrator rights).

Unicode true
SetCompressor /SOLID lzma
ManifestDPIAware true
RequestExecutionLevel user

!include MUI2.nsh
!include LogicLib.nsh
!include FileFunc.nsh
!include Sections.nsh
!include WinVer.nsh
!include x64.nsh

!define NAME "Dialog 11 Emulator"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${NAME}"

Name "${NAME}"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\${NAME}"
BrandingText "${NAME} ${VERSION}"
VIProductVersion "${VERSION}.0.0"
VIAddVersionKey /LANG=0 ProductName "${NAME}"
VIAddVersionKey /LANG=0 FileDescription "${NAME} Setup"
VIAddVersionKey /LANG=0 FileVersion "${VERSION}"
VIAddVersionKey /LANG=0 ProductVersion "${VERSION}"
VIAddVersionKey /LANG=0 LegalCopyright "MIT License"

!define MUI_ICON "emulator.ico"
!define MUI_UNICON "emulator.ico"
!define MUI_ABORTWARNING
!define MUI_COMPONENTSPAGE_NODESC
!define MUI_LANGDLL_ALLLANGUAGES
!define MUI_WELCOMEPAGE_TEXT "$(T_WELCOME)"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${FILES}\LICENSE.txt"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TEXT_LARGE
!define MUI_FINISHPAGE_TEXT "$(T_FINISH)"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "$(T_RUN)"
!define MUI_FINISHPAGE_RUN_FUNCTION Start
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE English
!insertmacro MUI_LANGUAGE German

!macro Text name de en
  LangString ${name} ${LANG_GERMAN} "${de}"
  LangString ${name} ${LANG_ENGLISH} "${en}"
!macroend
!insertmacro Text T_WELCOME "Installiert den Emulator der Steuerung Dialog 11 mit allem, was er braucht. Administratorrechte braucht nur der COM-Port für andere Programme; er wird dabei aus dem Internet geladen.$\r$\n$\r$\nFirmware ist nicht enthalten. Bereithalten: die EPROM-Inhalte der eigenen Steuerung und, falls vorhanden, die Parameterdatei (.TAP) der Maschine.$\r$\n$\r$\nEine vorhandene Installation wird aktualisiert, die Daten bleiben erhalten." "Installs the emulator of the Dialog 11 control with everything it needs. Only the COM port for other programs needs administrator rights; it is loaded from the internet.$\r$\n$\r$\nFirmware is not included. Have ready: the EPROM dumps of your own control and, if you have it, the parameter file (.TAP) of the machine.$\r$\n$\r$\nAn existing installation is updated, the data is kept."
!insertmacro Text T_FINISH "Nach dem Start öffnet sich der Browser. Dort die EPROM-Dateien und die Parameterdatei auf das Feld $\"Einrichten$\" ziehen, dann einschalten.$\r$\n$\r$\nBeenden: im Browser ausschalten, dann das schwarze Fenster schließen." "The browser opens after the start. Drop the EPROM files and the parameter file on the $\"Set up$\" field there, then switch on.$\r$\n$\r$\nTo end: switch off in the browser, then close the black window."
!insertmacro Text T_RUN "Emulator starten" "Start the emulator"
!insertmacro Text N_MAIN "Emulator (nötig)" "Emulator (required)"
!insertmacro Text N_DESKTOP "Symbol auf dem Desktop" "Icon on the desktop"
!insertmacro Text N_COM "COM-Port für andere Programme" "COM port for other programs"
!insertmacro Text D_COM "Lädt den USB-Treiber usbip-win2 (26 MB). Windows fragt nach Administratorrechten ..." "Loading the USB driver usbip-win2 (26 MB). Windows asks for administrator rights ..."
!insertmacro Text E_COM "Der COM-Port wurde nicht eingerichtet. Der Emulator läuft auch ohne; nachholen im Browser unter $\"Einrichten$\"." "The COM port was not set up. The emulator works without it; try again in the browser under $\"Set up$\"."
!insertmacro Text U_COM "Auch den USB-Treiber des COM-Ports (USBip) entfernen? Nein, wenn ein anderes Programm ihn benutzt." "Remove the USB driver of the COM port (USBip) too? No, if another program uses it."
!insertmacro Text E_OPEN "Der Emulator läuft noch. Bitte sein Fenster schließen, dann wiederholen." "The emulator is still running. Please close its window, then retry."
!insertmacro Text E_WIN "Nötig ist Windows 10 oder neuer, 64 Bit." "Windows 10 or newer, 64 bit, is required."
!insertmacro Text S_DATA "Datenordner" "Data folder"
!insertmacro Text S_README "Anleitung" "Instructions"
!insertmacro Text S_UNINST "Deinstallieren" "Uninstall"
!insertmacro Text U_DATA "Auch die Daten löschen? Das sind EPROM-Dateien, Parameterdatei, Programme und Einstellungen des Emulators in:" "Delete the data too? These are the EPROM files, parameter file, programs and settings of the emulator in:"

!macro CloseFn un
Function ${un}Closed
  IfFileExists "$INSTDIR\python\python.exe" 0 done
  again:
    ClearErrors                                   ; a running program cannot be opened for writing
    FileOpen $0 "$INSTDIR\python\python.exe" a
    ${If} ${Errors}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(E_OPEN)" /SD IDCANCEL IDRETRY again
      SetErrorLevel 3
      Abort
    ${EndIf}
    FileClose $0
  done:
FunctionEnd
!macroend
!insertmacro CloseFn ""
!insertmacro CloseFn "un."

; only what the setup itself put there
!macro RemoveProgram
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\d11"
  RMDir /r "$INSTDIR\native"
  Delete "$INSTDIR\installed.txt"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\README.txt"
  Delete "$INSTDIR\THIRD_PARTY_NOTICES.txt"
  Delete "$INSTDIR\emulator.ico"
!macroend

Section "$(N_MAIN)" SecMain
  SectionIn RO
  Call Closed
  !insertmacro RemoveProgram
  SetOutPath "$INSTDIR"
  File /r "${FILES}\*.*"
  File "emulator.ico"
  CreateDirectory "$LOCALAPPDATA\${NAME}"

  RMDir /r "$SMPROGRAMS\${NAME}"
  CreateDirectory "$SMPROGRAMS\${NAME}"
  CreateShortcut "$SMPROGRAMS\${NAME}\${NAME}.lnk" "$INSTDIR\python\python.exe" "-m d11" "$INSTDIR\emulator.ico"
  CreateShortcut "$SMPROGRAMS\${NAME}\$(S_DATA).lnk" "$LOCALAPPDATA\${NAME}"
  CreateShortcut "$SMPROGRAMS\${NAME}\$(S_README).lnk" "$INSTDIR\README.txt"
  CreateShortcut "$SMPROGRAMS\${NAME}\$(S_UNINST).lnk" "$INSTDIR\uninstall.exe"

  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "${KEY}" DisplayName "${NAME}"
  WriteRegStr HKCU "${KEY}" DisplayVersion "${VERSION}"
  WriteRegStr HKCU "${KEY}" DisplayIcon "$INSTDIR\emulator.ico"
  WriteRegStr HKCU "${KEY}" Publisher "Zendonir"
  WriteRegStr HKCU "${KEY}" URLInfoAbout "https://github.com/Zendonir/Deckel-Dialog-11-Emulator"
  WriteRegStr HKCU "${KEY}" InstallLocation "$INSTDIR"
  WriteRegStr HKCU "${KEY}" UninstallString '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${KEY}" QuietUninstallString '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${KEY}" NoModify 1
  WriteRegDWORD HKCU "${KEY}" NoRepair 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegDWORD HKCU "${KEY}" EstimatedSize $0
SectionEnd

Section "$(N_DESKTOP)" SecDesktop
  SetOutPath "$INSTDIR"
  CreateShortcut "$DESKTOP\${NAME}.lnk" "$INSTDIR\python\python.exe" "-m d11" "$INSTDIR\emulator.ico"
SectionEnd

Section "$(N_COM)" SecCom
  SetOutPath "$INSTDIR"
  DetailPrint "$(D_COM)"
  nsExec::ExecToLog '"$INSTDIR\python\python.exe" -m d11 driver'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_OK|MB_ICONEXCLAMATION "$(E_COM)" /SD IDOK
  ${EndIf}
SectionEnd

Section "-Note"                                   ; an update does not ask for the COM port again
  ${If} ${SectionIsSelected} ${SecCom}
    WriteRegDWORD HKCU "${KEY}" ComPort 1
  ${Else}
    ReadRegDWORD $0 HKCU "${KEY}" ComPort
    ${If} $0 == ""
      WriteRegDWORD HKCU "${KEY}" ComPort 0
    ${EndIf}
  ${EndIf}
SectionEnd

Function Start
  SetOutPath "$INSTDIR"
  ExecShell "" "$SMPROGRAMS\${NAME}\${NAME}.lnk"
FunctionEnd

Function .onInit
  ${If} $LANGUAGE != ${LANG_GERMAN}
    StrCpy $LANGUAGE ${LANG_ENGLISH}
  ${EndIf}
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "$(E_WIN)" /SD IDOK
    Abort
  ${EndIf}
  ReadRegStr $0 HKCU "${KEY}" InstallLocation
  ${If} $0 != ""
  ${AndIfNot} ${FileExists} "$DESKTOP\${NAME}.lnk"
    !insertmacro UnselectSection ${SecDesktop}    ; an update does not put the icon back
  ${EndIf}
  ReadRegDWORD $0 HKCU "${KEY}" ComPort
  ${If} $0 != ""
  ${OrIf} ${Silent}
    !insertmacro UnselectSection ${SecCom}
  ${EndIf}
  ${GetParameters} $9
  ClearErrors
  ${GetOptions} $9 "/COM=" $1
  ${If} $1 == 1
    !insertmacro SelectSection ${SecCom}
  ${EndIf}
  ClearErrors
  ${GetOptions} $9 "/DESKTOP=" $1
  ${IfNot} ${Errors}
  ${AndIf} $1 == 0
    !insertmacro UnselectSection ${SecDesktop}
  ${EndIf}
FunctionEnd

Function un.onInit
  ${If} $LANGUAGE != ${LANG_GERMAN}
    StrCpy $LANGUAGE ${LANG_ENGLISH}
  ${EndIf}
FunctionEnd

Section "Uninstall"
  Call un.Closed
  !insertmacro RemoveProgram
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  RMDir /r "$SMPROGRAMS\${NAME}"
  Delete "$DESKTOP\${NAME}.lnk"
  ReadRegDWORD $0 HKCU "${KEY}" ComPort
  DeleteRegKey HKCU "${KEY}"
  SetRegView 64
  ReadRegStr $1 HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\{199505b0-b93d-4521-a8c7-897818e0205a}_is1" UninstallString
  SetRegView lastused
  ${If} $0 == 1
  ${AndIf} $1 != ""
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "$(U_COM)" /SD IDNO IDNO nodriver
      StrCpy $1 $1 -1 1                           ; without the quotation marks
      ExecShellWait "runas" "$1" "/SILENT /NORESTART"
    nodriver:
  ${EndIf}
  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "$(U_DATA)$\r$\n$LOCALAPPDATA\${NAME}" /SD IDNO IDNO keep
    RMDir /r "$LOCALAPPDATA\${NAME}\firmware"
    RMDir /r "$LOCALAPPDATA\${NAME}\machine"
    RMDir /r "$LOCALAPPDATA\${NAME}\mods"
    RMDir /r "$LOCALAPPDATA\${NAME}\data"
    RMDir "$LOCALAPPDATA\${NAME}"
  keep:
SectionEnd
