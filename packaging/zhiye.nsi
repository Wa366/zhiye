Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"

!define APP_NAME "知页"
!define APP_VERSION "1.4.1"
!define APP_EXE "知页.exe"
!define APP_PUBLISHER "知页"
!define APP_REGKEY "Software\Zhiye"
!define APP_UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Zhiye"

Name "${APP_NAME}"
Caption "${APP_NAME} 安装"
OutFile "..\dist\知页-${APP_VERSION}-安装包.exe"
InstallDir "$LOCALAPPDATA\Programs\Zhiye"
InstallDirRegKey HKCU "${APP_REGKEY}" "InstallDir"
RequestExecutionLevel highest
SetCompressor /SOLID lzma
SetCompressorDictSize 32
ShowInstDetails nevershow
ShowUnInstDetails nevershow
BrandingText "知页 ${APP_VERSION} · 把读过的，变成会的"

VIProductVersion "1.4.1.0"
VIAddVersionKey /LANG=2052 "ProductName" "知页"
VIAddVersionKey /LANG=2052 "FileDescription" "知页 1.4.1 安装程序"
VIAddVersionKey /LANG=2052 "CompanyName" "知页"
VIAddVersionKey /LANG=2052 "LegalCopyright" "Copyright (C) 2026 知页"
VIAddVersionKey /LANG=2052 "FileVersion" "1.4.1"
VIAddVersionKey /LANG=2052 "ProductVersion" "1.4.1"
VIAddVersionKey /LANG=2052 "OriginalFilename" "知页-1.4.1-安装包.exe"
VIAddVersionKey /LANG=2052 "InternalName" "zhiye-setup"

!define MUI_ABORTWARNING
!define MUI_ICON "assets\zhiye.ico"
!define MUI_UNICON "assets\zhiye.ico"
!define MUI_WELCOMEPAGE_TITLE "欢迎安装知页"
!define MUI_WELCOMEPAGE_TEXT "知页是一个在本机运行的复习软件：导入资料阅读，标记批注，出题复习，还可以中英互译和练习英文情景对话。$\r$\n$\r$\n资料、批注和题目都保存在你的电脑上。点击“下一步”开始安装。"
!define MUI_DIRECTORYPAGE_TEXT_TOP "知页会安装到下面的文件夹。安装包默认按当前用户安装，不写入系统目录；如果 Windows 弹出“用户账户控制”提示，请选择“是”继续。"
!define MUI_FINISHPAGE_TITLE "知页已经安装好了"
!define MUI_FINISHPAGE_TEXT "点击“完成”可以立即启动知页。$\r$\n$\r$\n资料、批注和设置默认保存在：$\r$\n$LOCALAPPDATA\Zhiye"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP_EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "立即运行知页"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "知页需要 64 位 Windows。"
    Abort
  ${EndIf}
FunctionEnd

Section "安装知页" SecInstall
  SectionIn RO
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "..\dist\知页\*"
  File "使用说明.txt"
  WriteUninstaller "$INSTDIR\uninstall.exe"

  CreateDirectory "$LOCALAPPDATA\Zhiye"
  CreateDirectory "$SMPROGRAMS\知页"
  CreateShortCut "$SMPROGRAMS\知页\知页.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0
  CreateShortCut "$SMPROGRAMS\知页\使用说明.lnk" "$INSTDIR\使用说明.txt"
  CreateShortCut "$SMPROGRAMS\知页\打开数据目录.lnk" "$LOCALAPPDATA\Zhiye"
  CreateShortCut "$SMPROGRAMS\知页\卸载知页.lnk" "$INSTDIR\uninstall.exe"
  CreateShortCut "$DESKTOP\知页.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0

  WriteRegStr HKCU "${APP_REGKEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${APP_REGKEY}" "Version" "${APP_VERSION}"
  WriteRegStr HKCU "${APP_UNINSTKEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${APP_UNINSTKEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${APP_UNINSTKEY}" "Publisher" "${APP_PUBLISHER}"
  WriteRegStr HKCU "${APP_UNINSTKEY}" "DisplayIcon" "$INSTDIR\${APP_EXE},0"
  WriteRegStr HKCU "${APP_UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${APP_UNINSTKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${APP_UNINSTKEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${APP_UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${APP_UNINSTKEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegDWORD HKCU "${APP_UNINSTKEY}" "EstimatedSize" "$0"
SectionEnd

Section "Uninstall"
  SetShellVarContext current

  Delete "$DESKTOP\知页.lnk"
  Delete "$SMPROGRAMS\知页\知页.lnk"
  Delete "$SMPROGRAMS\知页\使用说明.lnk"
  Delete "$SMPROGRAMS\知页\打开数据目录.lnk"
  Delete "$SMPROGRAMS\知页\卸载知页.lnk"
  RMDir "$SMPROGRAMS\知页"

  Delete "$INSTDIR\${APP_EXE}"
  Delete "$INSTDIR\使用说明.txt"
  Delete "$INSTDIR\uninstall.exe"
  RMDir /r "$INSTDIR\_internal"
  RMDir "$INSTDIR"

  DeleteRegKey HKCU "${APP_UNINSTKEY}"
  DeleteRegKey HKCU "${APP_REGKEY}"

  IfSilent keep_data
  MessageBox MB_YESNO|MB_ICONQUESTION "是否同时删除知页在本机的所有资料、批注和设置？$\r$\n$\r$\n数据目录：$LOCALAPPDATA\Zhiye$\r$\n选择“否”会保留这些数据，方便以后重新安装时继续使用。" IDNO keep_data
  RMDir /r "$LOCALAPPDATA\Zhiye"
keep_data:
SectionEnd
