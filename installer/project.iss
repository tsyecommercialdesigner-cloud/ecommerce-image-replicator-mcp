#define ProjectType "mcp-server"
#define EntryId "ecommerce-image-replicator-mcp"
#define EntryName "电商竞品图复刻 MCP 维护工具"
#define TargetArch "x64"
#define PythonDirect
#define RuntimeBytes Int(RuntimeLength)
#define EnableRuntimeDownload
#include "..\openspec\specs\windows-installer\inno-setup\setup.iss"

[Code]
// Keep explicit offline choice for silent probes, local kits and the recovery entry.
var EirSourceSuggested: Boolean;

<event('CurPageChanged')>
procedure SelectOnlineForSingleDownload(CurPageID: Integer);
begin
  if EirSourceSuggested or (CurPageID <> ModePage.ID) then exit;
  EirSourceSuggested := True;
  if not WizardSilent and (ExpandConstant('{param:Bootstrap|}') = '') and
     (CompareText(ExtractFileName(ExpandConstant('{srcexe}')), 'Maintenance.exe') <> 0)
     and not FileExists(ExpandConstant('{src}\{#RuntimeName}')) then
    ModePage.SelectedValueIndex := 1;
end;
