import plistlib, shutil, hashlib, os
ROOT = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
B=ROOT; OC=f'{B}/boottree/EFI/OC'
p=f'{OC}/config.plist'
c=plistlib.load(open(p,'rb'))
add=c['Kernel']['Add']
for a in add:
    bp=a['BundlePath']
    if bp in ('VoodooPS2Controller.kext',
              'VoodooPS2Controller.kext/Contents/PlugIns/VoodooPS2Keyboard.kext'):
        a['Enabled']=True
    elif bp in ('VoodooPS2Controller.kext/Contents/PlugIns/VoodooInput.kext',
                'VoodooPS2Controller.kext/Contents/PlugIns/VoodooPS2Mouse.kext',
                'VoodooPS2Controller.kext/Contents/PlugIns/VoodooPS2Trackpad.kext'):
        a['Enabled']=False
plistlib.dump(c, open(p,'wb'), sort_keys=False)
for a in add:
    if 'VoodooPS2' in a['BundlePath']:
        print('KEXT', a['BundlePath'], a['Enabled'])
src=f'{B}/dl/x_VoodooPS2Controller-2.3.7-DEBUG/VoodooPS2Controller.kext'
dst=f'{OC}/Kexts/VoodooPS2Controller.kext'
targets=[
    ('Contents/MacOS/VoodooPS2Controller','Contents/MacOS/VoodooPS2Controller'),
    ('Contents/PlugIns/VoodooPS2Keyboard.kext/Contents/MacOS/VoodooPS2Keyboard','Contents/PlugIns/VoodooPS2Keyboard.kext/Contents/MacOS/VoodooPS2Keyboard'),
]
for s,d in targets:
    sp=f'{src}/{s}'; dp=f'{dst}/{d}'
    shutil.copy2(sp, dp)
    h=hashlib.sha256(open(dp,'rb').read()).hexdigest()
    print('BINARY', d, os.path.getsize(dp), h)
