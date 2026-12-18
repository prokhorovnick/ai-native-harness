import plistlib, shutil, os
p='/root/macos/boottree/EFI/OC/config.plist'
c=plistlib.load(open(p,'rb'))
c['Kernel']['Quirks']['ProvideCurrentCpuInfo']=True
c['Misc']['Debug']['Target']=0x49
c['Misc']['Serial']['Init']=True
plistlib.dump(c, open(p,'wb'), sort_keys=False)
shutil.copy2('/root/macos/dl/x_OCDBG/X64/EFI/OC/OpenCore.efi','/root/macos/boottree/EFI/OC/OpenCore.efi')
print('patched debug config and DEBUG OpenCore.efi', os.path.getsize('/root/macos/boottree/EFI/OC/OpenCore.efi'))
