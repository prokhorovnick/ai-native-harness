import plistlib
p='/root/macos/boottree/EFI/OC/config.plist'
c=plistlib.load(open(p,'rb'))
c['Kernel']['Quirks']['ProvideCurrentCpuInfo']=False
plistlib.dump(c, open(p,'wb'), sort_keys=False)
print('ProvideCurrentCpuInfo:', plistlib.load(open(p,'rb'))['Kernel']['Quirks']['ProvideCurrentCpuInfo'])
