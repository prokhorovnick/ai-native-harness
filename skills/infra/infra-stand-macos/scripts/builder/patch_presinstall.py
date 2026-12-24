import plistlib, shutil, os
ROOT = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
B=ROOT; OC=f'{B}/boottree/EFI/OC'
p=f'{OC}/config.plist'
c=plistlib.load(open(p,'rb'))
add=c['Kernel']['Add']
def entry(path, exe, comment):
    return {'Arch':'Any','BundlePath':path,'Comment':comment,'Enabled':True,'ExecutablePath':exe,'MaxKernel':'','MinKernel':'','PlistPath':'Contents/Info.plist'}
# remove existing keyboard entry then rebuild plugin group in order
add=[a for a in add if 'VoodooPS2' not in a['BundlePath']]
plugin_base='VoodooPS2Controller.kext/Contents/PlugIns/'
add += [
    entry('VoodooPS2Controller.kext','Contents/MacOS/VoodooPS2Controller','VoodooPS2Controller 2.3.7'),
    entry(plugin_base+'VoodooInput.kext','Contents/MacOS/VoodooInput','VoodooInput 1.1.4'),
    entry(plugin_base+'VoodooPS2Keyboard.kext','Contents/MacOS/VoodooPS2Keyboard','VoodooPS2Keyboard 2.3.7'),
    entry(plugin_base+'VoodooPS2Mouse.kext','Contents/MacOS/VoodooPS2Mouse','VoodooPS2Mouse 2.3.7'),
    entry(plugin_base+'VoodooPS2Trackpad.kext','Contents/MacOS/VoodooPS2Trackpad','VoodooPS2Trackpad 2.3.7'),
]
# keep MCE last
add=sorted(add, key=lambda a: 0 if a['BundlePath']!='MCEReporterDisabler.kext' else 1)
c['Kernel']['Add']=add
c['Kernel']['Quirks']['ProvideCurrentCpuInfo']=True
c['Misc']['Boot']['Timeout']=30
c['Misc']['Debug']['Target']=0
c['Misc']['Serial']['Init']=False
# boot-args final
ge=c['NVRAM']['Add']['7C436110-AB2A-4BBB-A880-FE41995C9F82']
ge['boot-args']='keepsyms=1 -v'
# ROM final port MAC fa:16:3e:d1:d2:97
c['PlatformInfo']['Generic']['ROM']=bytes.fromhex('fa163ed1d297')
plistlib.dump(c, open(p,'wb'), sort_keys=False)
print('kexts:', [a['BundlePath'] for a in add])
print('boot-args:', ge['boot-args'], 'ROM', c['PlatformInfo']['Generic']['ROM'].hex())
# ensure patched release OpenCore.efi is installed
shutil.copy2(f'{B}/OpenCore-release-patched.efi', f'{OC}/OpenCore.efi')
