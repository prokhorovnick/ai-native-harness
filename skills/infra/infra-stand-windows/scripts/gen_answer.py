#!/usr/bin/env python3
"""Builds the answer payload (autounattend.xml + oem/provision.json) for the Windows test VM.

Used inside the WinPE boot image (win11-iot-ltsc-2024-pe): WinPE applies install.wim index 2 offline,
copies C:\\OEM and autounattend.xml to the system disk, then specialize/OOBE runs with this answer.
The PE image must use hw_vif_model=e1000e (WinPE has no e1000 driver; Windows 11 has built-in e1000e).

Reads secrets from ~/.config/manage-windows/secrets.json (tester_password, mcp_auth_key)
and the SSH public key from ~/.config/manage-windows/id_ed25519.pub.
See references/deploy.md.
"""
import argparse
import json
import os
import re

ap = argparse.ArgumentParser()
ap.add_argument('--out', default='./answer', help='output directory')
ap.add_argument('--secrets', default=os.path.expanduser('~/.config/manage-windows/secrets.json'))
ap.add_argument('--pubkey-file', default=os.path.expanduser('~/.config/manage-windows/id_ed25519.pub'))
ap.add_argument('--computer-name', required=True, help='Windows computer name (max 15 chars)')
ap.add_argument('--account', default='tester')
ap.add_argument('--image-index', default=None, help='index of the Windows image inside install.wim')
ap.add_argument('--image-name', default='Windows 11 IoT Enterprise LTSC 2024', help='used when --image-index is not given')
ap.add_argument('--product-key', default='CGK42-GYN6Y-VD22B-BX98W-J8JXD', help='Windows 11 IoT Enterprise LTSC 2024 KMS client key (selects the edition)')
ap.add_argument('--office-ip', required=True, help='IP of the office server: the only allowed source for RDP/SSH/MCP')
ap.add_argument('--idle-minutes', type=int, default=30)
ap.add_argument('--mcp-port', type=int, default=8000)
ap.add_argument('--specialize-xml', default=None,
                help='Specialize.xml из образа: в ответе будет копия без блока Microsoft-Windows-Sysprep-SpBcd')
args = ap.parse_args()

sec = json.load(open(args.secrets))
pw = sec['tester_password']
mcp_key = sec['mcp_auth_key']
pubkey = open(args.pubkey_file).read().strip()
ACCOUNT = args.account
PC = args.computer_name

install_from = (
    f'<Metadata wcm:action="add"><Key>/IMAGE/INDEX</Key><Value>{args.image_index}</Value></Metadata>'
    if args.image_index else
    f'<Metadata wcm:action="add"><Key>/IMAGE/NAME</Key><Value>{args.image_name}</Value></Metadata>'
)

xml = f'''<?xml version="1.0" encoding="utf-8"?>
<unattend xmlns="urn:schemas-microsoft-com:unattend">
  <settings pass="windowsPE">
    <component name="Microsoft-Windows-International-Core-WinPE" processorArchitecture="amd64" publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
      <SetupUILanguage><UILanguage>en-US</UILanguage></SetupUILanguage>
      <InputLocale>en-US</InputLocale>
      <SystemLocale>en-US</SystemLocale>
      <UILanguage>en-US</UILanguage>
      <UserLocale>en-US</UserLocale>
    </component>
    <component name="Microsoft-Windows-Setup" processorArchitecture="amd64" publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
      <RunSynchronous>
        <RunSynchronousCommand wcm:action="add"><Order>1</Order><Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassTPMCheck /t REG_DWORD /d 1 /f</Path></RunSynchronousCommand>
        <RunSynchronousCommand wcm:action="add"><Order>2</Order><Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassSecureBootCheck /t REG_DWORD /d 1 /f</Path></RunSynchronousCommand>
        <RunSynchronousCommand wcm:action="add"><Order>3</Order><Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassRAMCheck /t REG_DWORD /d 1 /f</Path></RunSynchronousCommand>
        <RunSynchronousCommand wcm:action="add"><Order>4</Order><Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassCPUCheck /t REG_DWORD /d 1 /f</Path></RunSynchronousCommand>
        <RunSynchronousCommand wcm:action="add"><Order>5</Order><Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassStorageCheck /t REG_DWORD /d 1 /f</Path></RunSynchronousCommand>
        <RunSynchronousCommand wcm:action="add"><Order>6</Order><Path>reg add HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\OOBE /v BypassNRO /t REG_DWORD /d 1 /f</Path></RunSynchronousCommand>
      </RunSynchronous>
      <DiskConfiguration>
        <Disk wcm:action="add">
          <DiskID>0</DiskID>
          <WillWipeDisk>true</WillWipeDisk>
          <CreatePartitions>
            <CreatePartition wcm:action="add"><Order>1</Order><Type>Primary</Type><Size>2048</Size></CreatePartition>
            <CreatePartition wcm:action="add"><Order>2</Order><Type>Primary</Type><Extend>true</Extend></CreatePartition>
          </CreatePartitions>
          <ModifyPartitions>
            <ModifyPartition wcm:action="add"><Order>1</Order><PartitionID>1</PartitionID><Active>true</Active><Format>NTFS</Format><Label>System</Label></ModifyPartition>
            <ModifyPartition wcm:action="add"><Order>2</Order><PartitionID>2</PartitionID><Format>NTFS</Format><Label>Windows</Label><Letter>C</Letter></ModifyPartition>
          </ModifyPartitions>
        </Disk>
        <WillShowUI>OnError</WillShowUI>
      </DiskConfiguration>
      <ImageInstall>
        <OSImage>
          <InstallFrom>
            {install_from}
          </InstallFrom>
          <InstallTo>
            <DiskID>0</DiskID>
            <PartitionID>2</PartitionID>
          </InstallTo>
          <WillShowUI>OnError</WillShowUI>
        </OSImage>
      </ImageInstall>
      <UserData>
        <AcceptEula>true</AcceptEula>
        <FullName>{ACCOUNT}</FullName>
        <Organization>office</Organization>
        <ProductKey>
          <Key>{args.product_key}</Key>
          <WillShowUI>OnError</WillShowUI>
        </ProductKey>
      </UserData>
    </component>
  </settings>
  <settings pass="specialize">
    <component name="Microsoft-Windows-Shell-Setup" processorArchitecture="amd64" publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
      <ComputerName>{PC}</ComputerName>
      <TimeZone>UTC</TimeZone>
      <RegisteredOwner>{ACCOUNT}</RegisteredOwner>
      <RegisteredOrganization>office</RegisteredOrganization>
    </component>
  </settings>
  <settings pass="oobeSystem">
    <component name="Microsoft-Windows-International-Core" processorArchitecture="amd64" publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
      <InputLocale>en-US</InputLocale>
      <SystemLocale>en-US</SystemLocale>
      <UILanguage>en-US</UILanguage>
      <UserLocale>en-US</UserLocale>
    </component>
    <component name="Microsoft-Windows-Shell-Setup" processorArchitecture="amd64" publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
      <OOBE>
        <HideEULAPage>true</HideEULAPage>
        <HideLocalAccountScreen>true</HideLocalAccountScreen>
        <HideOEMRegistrationScreen>true</HideOEMRegistrationScreen>
        <HideOnlineAccountScreens>true</HideOnlineAccountScreens>
        <HideWirelessSetupInOOBE>true</HideWirelessSetupInOOBE>
        <ProtectYourPC>3</ProtectYourPC>
      </OOBE>
      <UserAccounts>
        <LocalAccounts>
          <LocalAccount wcm:action="add">
            <Name>{ACCOUNT}</Name>
            <DisplayName>{ACCOUNT}</DisplayName>
            <Group>Administrators</Group>
            <Password><Value>{pw}</Value><PlainText>true</PlainText></Password>
          </LocalAccount>
        </LocalAccounts>
      </UserAccounts>
      <AutoLogon>
        <Password><Value>{pw}</Value><PlainText>true</PlainText></Password>
        <Enabled>true</Enabled>
        <LogonCount>3</LogonCount>
        <Username>{ACCOUNT}</Username>
      </AutoLogon>
      <FirstLogonCommands>
        <SynchronousCommand wcm:action="add">
          <Order>1</Order>
          <CommandLine>powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "while (-not (Test-Path 'C:\\OEM\\provision.ps1')) {{ Start-Sleep -Seconds 2 }}; Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','C:\\OEM\\provision.ps1' -Wait"</CommandLine>
          <Description>wait for C:\\OEM\\provision.ps1 and run provisioning</Description>
        </SynchronousCommand>
      </FirstLogonCommands>
    </component>
  </settings>
</unattend>
'''

os.makedirs(os.path.join(args.out, 'oem'), exist_ok=True)
src_oem = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'oem')
for name in ('idle-shutdown.ps1', 'provision.ps1'):
    dst = os.path.join(args.out, 'oem', name)
    if not os.path.exists(dst):
        with open(os.path.join(src_oem, name), 'r', encoding='utf-8') as fi, open(dst, 'w', encoding='utf-8') as fo:
            fo.write(fi.read())
with open(os.path.join(args.out, 'autounattend.xml'), 'w', encoding='utf-8') as f:
    f.write(xml.replace('\n', '\r\n'))
prov = {
    'tester_password': pw,
    'mcp_auth_key': mcp_key,
    'ssh_pubkey': pubkey,
    'office_ip': args.office_ip,
    'idle_minutes': args.idle_minutes,
    'mcp_port': args.mcp_port,
}
with open(os.path.join(args.out, 'oem', 'provision.json'), 'w', encoding='utf-8') as f:
    json.dump(prov, f, indent=1)
if args.specialize_xml:
    # Модуль BCD этапа specialize падает с 0xC0000098 на применённом образе: блок удаляется.
    data = open(args.specialize_xml, 'rb').read()
    patched, count = re.subn(rb'<imaging\b(?:(?!</imaging>).)*?Microsoft-Windows-Sysprep-SpBcd.*?</imaging>', b'', data, flags=re.S)
    if count < 1:
        raise SystemExit(f'блок Microsoft-Windows-Sysprep-SpBcd в {args.specialize_xml} не найден')
    with open(os.path.join(args.out, 'Specialize.xml'), 'wb') as f:
        f.write(patched)
print('written', args.out, 'image:', args.image_index or args.image_name, 'idle:', args.idle_minutes)
