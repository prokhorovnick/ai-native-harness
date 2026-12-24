import os
ROOT = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
import plistlib
p=os.path.join(ROOT, '/boottree/EFI/OC/config.plist')
c=plistlib.load(open(p,'rb'))
c['Kernel']['Quirks']['ProvideCurrentCpuInfo']=False
plistlib.dump(c, open(p,'wb'), sort_keys=False)
print('ProvideCurrentCpuInfo:', plistlib.load(open(p,'rb'))['Kernel']['Quirks']['ProvideCurrentCpuInfo'])
