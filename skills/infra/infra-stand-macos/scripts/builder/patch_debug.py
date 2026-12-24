import plistlib, shutil, os
ROOT = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
p=os.path.join(ROOT, '/boottree/EFI/OC/config.plist')
c=plistlib.load(open(p,'rb'))
c['Kernel']['Quirks']['ProvideCurrentCpuInfo']=True
c['Misc']['Debug']['Target']=0x49
c['Misc']['Serial']['Init']=True
plistlib.dump(c, open(p,'wb'), sort_keys=False)
shutil.copy2(os.path.join(ROOT, '/dl/x_OCDBG/X64/EFI/OC/OpenCore.efi'),os.path.join(ROOT, '/boottree/EFI/OC/OpenCore.efi'))
print('patched debug config and DEBUG OpenCore.efi', os.path.getsize(os.path.join(ROOT, '/boottree/EFI/OC/OpenCore.efi')))
