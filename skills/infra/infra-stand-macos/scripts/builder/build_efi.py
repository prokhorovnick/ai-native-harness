#!/usr/bin/env python3
import os, sys, json, shutil, plistlib, subprocess, uuid, hashlib

B = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
DL = f'{B}/dl'
KVM = f'{B}/OSX-KVM'
OUT = f'{B}/boottree'
SER = os.environ.get('MACOS_SERIAL', 'SERIAL' + uuid.uuid4().hex[:5].upper())
MLB = os.environ.get('MACOS_MLB', 'MLB' + uuid.uuid4().hex[:14].upper())
UUID = str(uuid.uuid4())
MAC = os.environ.get('MACOS_ROM_MAC', '02:' + ':'.join(f'{b:02x}' for b in os.urandom(5)))
ROM = bytes.fromhex(MAC.replace(':', ''))

# clean output
if os.path.exists(OUT):
    shutil.rmtree(OUT)
efi = f'{OUT}/EFI'
oc = f'{efi}/OC'
os.makedirs(f'{efi}/BOOT'); os.makedirs(f'{oc}/Drivers'); os.makedirs(f'{oc}/ACPI'); os.makedirs(f'{oc}/Kexts')

ocr = f'{DL}/x_OpenCore-1.0.8-RELEASE/X64/EFI'
shutil.copy2(f'{ocr}/BOOT/BOOTx64.efi', f'{efi}/BOOT/BOOTx64.efi')
shutil.copy2(f'{ocr}/OC/OpenCore.efi', f'{oc}/OpenCore.efi')
for drv in ['OpenCanopy.efi','OpenHfsPlus.efi','OpenRuntime.efi','ResetNvramEntry.efi','ToggleSipEntry.efi']:
    shutil.copy2(f'{ocr}/OC/Drivers/{drv}', f'{oc}/Drivers/{drv}')
# Resources from OSX-KVM (full icons), plus any from OpenCore release
shutil.copytree(f'{KVM}/OpenCore/EFI/OC/Resources', f'{oc}/Resources')
# ACPI
shutil.copy2(f'{KVM}/OpenCore/EFI/OC/ACPI/SSDT-EC.aml', f'{oc}/ACPI/SSDT-EC.aml')
shutil.copy2(f'{DL}/x_OpenCore-1.0.8-RELEASE/Docs/AcpiSamples/Binaries/SSDT-EC-USBX.aml', f'{oc}/ACPI/SSDT-USBX.aml')
# Kexts
shutil.copytree(f'{DL}/x_Lilu-1.7.2-RELEASE/Lilu.kext', f'{oc}/Kexts/Lilu.kext')
shutil.copytree(f'{DL}/x_VirtualSMC-1.3.8-RELEASE/Kexts/VirtualSMC.kext', f'{oc}/Kexts/VirtualSMC.kext')
shutil.copytree(f'{DL}/x_WhateverGreen-1.7.1-RELEASE/WhateverGreen.kext', f'{oc}/Kexts/WhateverGreen.kext')
shutil.copytree(f'{DL}/x_VoodooPS2Controller-2.3.7-RELEASE/VoodooPS2Controller.kext', f'{oc}/Kexts/VoodooPS2Controller.kext')
shutil.copytree(f'{KVM}/OpenCore/EFI/OC/Kexts/MCEReporterDisabler.kext', f'{oc}/Kexts/MCEReporterDisabler.kext')

# config
config = plistlib.load(open(f'{KVM}/OpenCore/config.plist','rb'))
G = '7C436110-AB2A-4BBB-A880-FE41995C9F82'
config['NVRAM']['Add'][G]['boot-args'] = 'keepsyms=1 -v'
config['NVRAM']['Add'][G]['prev-lang:kbd'] = b'en-US:0'
config['Misc']['Boot']['Timeout'] = 5
pg = config['PlatformInfo']['Generic']
pg['SystemProductName'] = 'iMac19,1'
pg['SystemSerialNumber'] = SER
pg['MLB'] = MLB
pg['SystemUUID'] = UUID
pg['ROM'] = ROM
# Kernel Add: keep only listed kexts (from templates)
def entry(bundle, exe, plist='Contents/Info.plist', comment=None, minkernel=''):
    return {'Arch':'Any','BundlePath':bundle,'Comment':comment or bundle,'Enabled':True,
            'ExecutablePath':exe,'MaxKernel':'','MinKernel':minkernel,'PlistPath':plist}
config['Kernel']['Add'] = [
    entry('Lilu.kext','Contents/MacOS/Lilu', comment='Lilu 1.7.2'),
    entry('VirtualSMC.kext','Contents/MacOS/VirtualSMC', comment='VirtualSMC 1.3.8'),
    entry('WhateverGreen.kext','Contents/MacOS/WhateverGreen', comment='WhateverGreen 1.7.1'),
    entry('VoodooPS2Controller.kext','Contents/MacOS/VoodooPS2Controller', comment='VoodooPS2Controller 2.3.7'),
    entry('VoodooPS2Controller.kext/Contents/PlugIns/VoodooPS2Keyboard.kext','Contents/MacOS/VoodooPS2Keyboard', comment='VoodooPS2Keyboard 2.3.7'),
    entry('MCEReporterDisabler.kext','', comment='MCEReporterDisabler 0.5 (substitutes AppleMCEReporterDisabler)', minkernel='21.0.0'),
]
# keep DummyPowerManagement true (substitutes NullCPUPowerManagement.kext)
config['Kernel']['Emulate']['DummyPowerManagement'] = True
# ACPI entries present
paths = [a.get('Path') for a in config['ACPI']['Add']]
for p in ['SSDT-EC.aml','SSDT-USBX.aml']:
    if p not in paths:
        config['ACPI']['Add'].append({'Comment':p,'Enabled':True,'Path':p})
with open(f'{oc}/config.plist','wb') as f:
    plistlib.dump(config, f, sort_keys=False)

# create ESP image 512 MiB
esp = f'{B}/esp.img'
subprocess.run(['truncate','-s','512M',esp], check=True)
subprocess.run(['mkfs.vfat','-F','32','-n','EFI',esp], check=True, stdout=subprocess.DEVNULL)
env = dict(os.environ, MTOOLS_SKIP_CHECK='1')
subprocess.run(['mcopy','-s','-i',esp,f'{OUT}/EFI','::/'], check=True, env=env)
print('ESP populated')

# combined 70G raw disk: p1 ESP 512M @2048, p2 recovery HFS+ @1050624 len 5619408
raw = f'{B}/combined.raw'
if os.path.exists(raw): os.remove(raw)
subprocess.run(['truncate','-s','70G',raw], check=True)
subprocess.run(['sgdisk','-o','-n','1:2048:1050623','-t','1:ef00','-c','1:EFI System',
                '-n','2:1050624:6660031','-t','2:af00','-c','2:MacOS Base System',raw], check=True)
with open(raw,'r+b') as f:
    # write ESP at sector 2048
    f.seek(2048*512)
    with open(esp,'rb') as src:
        shutil.copyfileobj(src, f, length=512*1024*1024)
    # write BaseSystem HFS+ partition (sectors 409640..6029047) at sector 1050624
    bs = f'{B}/recovery/com.apple.recovery.boot/BaseSystem.img'
    f.seek(1050624*512)
    with open(bs,'rb') as src:
        src.seek(409640*512)
        remaining = 5619408*512
        while remaining > 0:
            chunk = src.read(min(16*1024*1024, remaining))
            if not chunk: break
            f.write(chunk); remaining -= len(chunk)
print('combined raw written')

# qemu-img convert compressed qcow2
qcow = f'{B}/macos-opencore-boot.qcow2'
subprocess.run(['qemu-img','convert','-c','-O','qcow2',raw,qcow], check=True)
subprocess.run(['qemu-img','info',qcow], check=True)
print('qcow2 size', os.path.getsize(qcow))

# save metadata
meta = {
 'serial': SER, 'mlb': MLB, 'uuid': UUID, 'rom_mac': MAC,
 'opencore': '1.0.8 RELEASE (2026-09-27)',
 'kexts': {'Lilu':'1.7.2','VirtualSMC':'1.3.8','WhateverGreen':'1.7.1','VoodooPS2Controller':'2.3.7',
           'MCEReporterDisabler':'0.5 (RehabMan, from OSX-KVM)'},
 'nullcpu_substitute': 'Kernel->Emulate->DummyPowerManagement=true (NullCPUPowerManagement.kext not available prebuilt; source only)',
 'qcow2_sha256': hashlib.sha256(open(qcow,'rb').read()).hexdigest(),
 'qcow2_size': os.path.getsize(qcow),
}
json.dump(meta, open(f'{B}/build_meta.json','w'), indent=1)
print(json.dumps(meta, indent=1))
