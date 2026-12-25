#!/usr/bin/env python3
import os, plistlib, subprocess, shutil, sys, hashlib, json
ROOT = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
B=ROOT; OC=f'{B}/boottree/EFI/OC'
# remove SSDT-USBX from config and folder
cfg = plistlib.load(open(f'{OC}/config.plist','rb'))
cfg['ACPI']['Add'] = [a for a in cfg['ACPI']['Add'] if a.get('Path') != 'SSDT-USBX.aml']
with open(f'{OC}/config.plist','wb') as f: plistlib.dump(cfg, f, sort_keys=False)
p=f'{OC}/ACPI/SSDT-USBX.aml'
if os.path.exists(p): os.remove(p)
print('ACPI Add:', [a.get('Path') for a in cfg['ACPI']['Add']], 'files:', os.listdir(f'{OC}/ACPI'))
# rebuild ESP
esp=f'{B}/esp.img'
if os.path.exists(esp): os.remove(esp)
subprocess.run(['truncate','-s','512M',esp], check=True)
subprocess.run(['mkfs.vfat','-F','32','-n','EFI',esp], check=True, stdout=subprocess.DEVNULL)
env=dict(os.environ, MTOOLS_SKIP_CHECK='1')
subprocess.run(['mcopy','-s','-i',esp,f'{B}/boottree/EFI','::/'], check=True, env=env)
# дополнительные файлы в корень ESP (например, пакет установки для recovery без сети)
extra=os.environ.get('MACOS_BUILDER_ESP_EXTRA')
if extra and os.path.isdir(extra):
    names=sorted(os.listdir(extra))
    for name in names:
        subprocess.run(['mcopy','-i',esp,os.path.join(extra,name),'::/'], check=True, env=env)
    print('ESP extra files:', names)
# write ESP into combined.raw at 2048*512
with open(f'{B}/combined.raw','r+b') as f:
    f.seek(2048*512)
    with open(esp,'rb') as src: shutil.copyfileobj(src, f, length=512*1024*1024)
print('ESP updated in combined.raw')
if os.environ.get('MACOS_BUILDER_SKIP_CONVERT'):
    raise SystemExit(0)
qcow=f'{B}/macos-opencore-boot.qcow2'
subprocess.run(['qemu-img','convert','-c','-O','qcow2',f'{B}/combined.raw',qcow], check=True)
h=hashlib.sha256(open(qcow,'rb').read()).hexdigest()
print('qcow2', os.path.getsize(qcow), h)
