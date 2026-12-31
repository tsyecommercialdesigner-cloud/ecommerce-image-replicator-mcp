// Included only by setup.iss. No app files, persistent state or uninstall registration here.
#ifdef DemoOnly
  #error DemoOnly cannot run Python
#endif
#ifdef StartMenuEntry
  #error Persistent entry ownership belongs to the project in PythonDirect mode
#endif
#if (Len(RuntimeSHA256) != 64) || (RuntimeBytes <= 0) || (RuntimeVersion == "")
  #error Pin the reviewed Windows x64 embeddable runtime
#endif
#define PinIndex
#sub CheckDigest
  #if !Pos(Copy(LowerCase(RuntimeSHA256), PinIndex, 1), "0123456789abcdef")
    #error Invalid runtime SHA-256
  #endif
#endsub
#for {PinIndex = 1; PinIndex <= 64; PinIndex++} CheckDigest
#sub CheckRuntimeChar
  #if !Pos(Copy(RuntimeVersion, PinIndex, 1), "0123456789.")
    #error Invalid runtime version
  #endif
#endsub
#for {PinIndex = 1; PinIndex <= Len(RuntimeVersion); PinIndex++} CheckRuntimeChar
#if (Pos("..", RuntimeVersion) > 0) || (Copy(RuntimeVersion, 1, 1) == ".") || (Copy(RuntimeVersion, Len(RuntimeVersion), 1) == ".")
  #error Invalid runtime path
#endif
#define RuntimeName "python-" + RuntimeVersion + "-embed-amd64.zip"

[Messages]
ReadyLabel1=即将启动 [name] 的维护工具。
FinishedHeadingLabel=维护工具已退出
FinishedLabel=请以项目维护工具的核验结果及后续指引为准。
FinishedLabelNoIcons=请以项目维护工具的核验结果及后续指引为准。

[Files]
Source: "{#PayloadSource}"; DestName: "maintenance.zip"; Flags: dontcopy; Hash: "{#PayloadSHA256}"

[Code]
var
  ModePage: TInputOptionWizardPage;
  Attempted: Boolean;

procedure InitializeWizard;
var
  Mode: String;
begin
  Mode := Lowercase(ExpandConstant('{param:Bootstrap|offline}'));
  ModePage := CreateInputOptionPage(wpWelcome, '选择维护材料来源',
    '启动后由项目工具核对实例、版本和操作权限。',
    '离线时请将 {#RuntimeName} 和配套材料放在入口旁。缺件时停止。', True, False);
  ModePage.Add('离线使用本地材料');
  ModePage.SelectedValueIndex := 0;
#ifdef EnableRuntimeDownload
  ModePage.Add('联网从 Python 官网下载指定运行环境，并允许项目工具获取发行材料');
  if Mode = 'online' then ModePage.SelectedValueIndex := 1
  else
#endif
  if Mode <> 'offline' then RaiseException('该入口不支持所选模式。');
end;

procedure CheckLength(const FileName: String);
var
  Size: Int64;
begin
  if not FileSize64(FileName, Size) or (Size <> {#RuntimeBytes}) then
    RaiseException('Python 运行包缺失或长度不符，请重新准备该版本材料。');
end;

procedure RunMaintenance;
var
  Archive, Payload, RuntimeDir, ToolDir, Mode, Input, Params: String;
  Code: Integer;
begin
  Archive := ExpandConstant('{tmp}\{#RuntimeName}');
  Payload := ExpandConstant('{tmp}\maintenance.zip');
  RuntimeDir := ExpandConstant('{tmp}\runtime');
  ToolDir := ExpandConstant('{tmp}\tool');
  Mode := 'offline';
#ifdef EnableRuntimeDownload
  if ModePage.SelectedValueIndex = 1 then begin
    Mode := 'online';
    DownloadTemporaryFile('https://www.python.org/ftp/python/{#RuntimeVersion}/{#RuntimeName}',
      '{#RuntimeName}', '{#RuntimeSHA256}', nil);
  end else
#endif
  begin
    Input := ExpandConstant('{src}\{#RuntimeName}');
    CheckLength(Input);
    if not CopyFile(Input, Archive, True) then RaiseException('无法暂存本地运行包。');
  end;

  ExtractTemporaryFile('maintenance.zip');
  CheckLength(Archive);
  if (CompareText(GetSHA256OfFile(Archive), '{#RuntimeSHA256}') <> 0) or
     (CompareText(GetSHA256OfFile(Payload), '{#PayloadSHA256}') <> 0) then
    RaiseException('运行包或维护工具与已核验版本不符，已停止。');

  // Only the two build-approved archives may be expanded before Python starts.
  if not CreateDir(RuntimeDir) or not CreateDir(ToolDir) then
    RaiseException('无法创建独立临时目录。');
  ExtractArchive(Archive, RuntimeDir, '', True, nil);
  ExtractArchive(Payload, ToolDir, '', True, nil);
  if not FileExists(RuntimeDir + '\python.exe') or not FileExists(ToolDir + '\bootstrap.py') then
    RaiseException('缺少私有解释器或项目维护入口。');

  Params := '-I -B -S "' + ToolDir + '\bootstrap.py" --mode ' + Mode +
    ' --launcher "' + ExpandConstant('{srcexe}') + '" --runtime-archive "' + Archive +
    '" --maintenance-archive "' + Payload + '" --entry-version {#EntryVersion}';
  if not Exec(RuntimeDir + '\python.exe', Params, ToolDir, SW_SHOWNORMAL, ewWaitUntilTerminated, Code) then
    RaiseException('无法启动项目维护工具。' + SysErrorMessage(Code));
  if Code <> 0 then
    RaiseException(Format('维护工具返回 %d。请查看项目提示，先核实现场及恢复记录。', [Code]));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '本次已尝试启动。请先确认项目状态，退出后重新打开。';
  if Attempted then Exit;
  Attempted := True;
  try
    RunMaintenance;
    Result := '';
  except
    Result := GetExceptionMessage;
    if Result = '' then Result := '维护工具启动或执行失败，请保留现场。';
  end;
end;
