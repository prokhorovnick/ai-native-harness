import os
ROOT = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
import plistlib, shutil
B=ROOT; OC=f'{B}/boottree/EFI/OC'
shutil.copy2(f'{B}/OpenCore-release-patched.efi', f'{OC}/OpenCore.efi')
p=f'{OC}/config.plist'
c=plistlib.load(open(p,'rb'))
c['Misc']['Boot']['Timeout']=30
c['Misc']['Debug']['Target']=0
c['Misc']['Serial']['Init']=False
c['Kernel']['Quirks']['ProvideCurrentCpuInfo']=True
plistlib.dump(c, open(p,'wb'), sort_keys=False)
print('installed patched RELEASE, Timeout', plistlib.load(open(p,'rb'))['Misc']['Boot']['Timeout'])
