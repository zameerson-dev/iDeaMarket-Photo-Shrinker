; ==========================================================================
;  iDeaMarket Photo Shrinker - Windows installer (NSIS 3)
;  Installs for the current user only (no administrator password needed).
;  Build:  makensis -DSTAGE=<folder with python\ and app\> -DOUTDIR=<output folder> this_file.nsi
; ==========================================================================
Unicode true

!ifndef STAGE
  !define STAGE "stage"
!endif
!ifndef OUTDIR
  !define OUTDIR "."
!endif

!define APPNAME      "iDeaMarket Photo Shrinker"
!define APPVERSION   "1.3.0"
!define PUBLISHER    "iDeaMarket"
!define APPEXE_DIR   "$INSTDIR\app"
!define PYTHONW      "$INSTDIR\python\pythonw.exe"
!define APPSCRIPT    "$INSTDIR\app\iDeaMarket_Photo_Shrinker.py"
!define APPICON      "$INSTDIR\app\assets\app_icon.ico"
!define UNINSTKEY    "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}"

Name "${APPNAME}"
OutFile "${OUTDIR}\iDeaMarket_Photo_Shrinker_Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\${APPNAME}"
InstallDirRegKey HKCU "${UNINSTKEY}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "iDeaMarket - Powered by iDeaMarket"
Icon "${STAGE}\app\assets\app_icon.ico"
UninstallIcon "${STAGE}\app\assets\app_icon.ico"

VIProductVersion "1.3.0.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "CompanyName" "${PUBLISHER}"
VIAddVersionKey "FileDescription" "${APPNAME} installer"
VIAddVersionKey "FileVersion" "${APPVERSION}"
VIAddVersionKey "LegalCopyright" "Free to use - iDeaMarket"

!include "MUI2.nsh"
!define MUI_ABORTWARNING
!define MUI_ICON "${STAGE}\app\assets\app_icon.ico"
!define MUI_UNICON "${STAGE}\app\assets\app_icon.ico"
!define MUI_WELCOMEPAGE_TITLE "Welcome to ${APPNAME}"
!define MUI_WELCOMEPAGE_TEXT "This installs ${APPNAME} on your computer.$\r$\n$\r$\nCompress your website images - faster pages, less bandwidth and better SEO. It works 100% offline, and your photos never leave your computer.$\r$\n$\r$\nPowered by iDeaMarket.$\r$\n$\r$\nClick Next to continue."
!define MUI_FINISHPAGE_RUN "${PYTHONW}"
!define MUI_FINISHPAGE_RUN_PARAMETERS "$\"${APPSCRIPT}$\""
!define MUI_FINISHPAGE_RUN_TEXT "Start ${APPNAME}"
!define MUI_FINISHPAGE_SHOWREADME ""

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Install ${APPNAME}" SEC_MAIN
  SetOutPath "$INSTDIR\python"
  File /r "${STAGE}\python\*.*"
  SetOutPath "$INSTDIR\app"
  File "${STAGE}\app\compressor.py"
  File "${STAGE}\app\iDeaMarket_Photo_Shrinker.py"
  SetOutPath "$INSTDIR\app\assets"
  File /r "${STAGE}\app\assets\*.*"
  SetOutPath "$INSTDIR"

  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "${PYTHONW}" "$\"${APPSCRIPT}$\"" "${APPICON}" 0 SW_SHOWNORMAL "" "${APPNAME}"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Uninstall ${APPNAME}.lnk" "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "${PYTHONW}" "$\"${APPSCRIPT}$\"" "${APPICON}" 0 SW_SHOWNORMAL "" "${APPNAME}"

  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${APPVERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayIcon" "${APPICON}"
  WriteRegStr HKCU "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTKEY}" "UninstallString" "$\"$INSTDIR\Uninstall.exe$\""
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  Delete "$DESKTOP\${APPNAME}.lnk"
  Delete "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk"
  Delete "$SMPROGRAMS\${APPNAME}\Uninstall ${APPNAME}.lnk"
  RMDir "$SMPROGRAMS\${APPNAME}"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTKEY}"
  ; your compressed photos are NOT touched - they live in the folders you chose
SectionEnd
