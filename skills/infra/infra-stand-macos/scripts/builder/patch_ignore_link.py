import os
ROOT = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
import plistlib
p=os.path.join(ROOT, '/boottree/EFI/OC/config.plist')
c=plistlib.load(open(p,'rb'))
dp=c.setdefault('DeviceProperties',{}).setdefault('Add',{})
for i in range(5):
    key=f'PciRoot(0x0)/Pci(0x2,0x{i})'
    d=dp.setdefault(key,{})
    d.pop('IOPCIExpressLinkStatus',None); d.pop('IOPCIExpressSlotStatus',None)
    d['pci-ignore-linkstatus']=b'\x01'
# remove any accidental from prior attempts
for k in list(dp.keys()):
    if 'IOPCIExpress' in str(dp[k]):
        dp[k].pop('IOPCIExpressLinkStatus',None); dp[k].pop('IOPCIExpressSlotStatus',None)
plistlib.dump(c, open(p,'wb'), sort_keys=False)
print('DeviceProperties.Add entries:', {k:v for k,v in dp.items() if 'Pci(0x2,' in k})
G='7C436110-AB2A-4BBB-A880-FE41995C9F82'
print('boot-args:', c['NVRAM']['Add'][G]['boot-args'])
