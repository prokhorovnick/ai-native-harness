import plistlib
p='/root/macos/boottree/EFI/OC/config.plist'
c=plistlib.load(open(p,'rb'))
print('old ActivateHpetSupport:', c['UEFI']['Quirks'].get('ActivateHpetSupport'))
c['UEFI']['Quirks']['ActivateHpetSupport']=True
plistlib.dump(c, open(p,'wb'), sort_keys=False)
print('new:', plistlib.load(open(p,'rb'))['UEFI']['Quirks']['ActivateHpetSupport'])
