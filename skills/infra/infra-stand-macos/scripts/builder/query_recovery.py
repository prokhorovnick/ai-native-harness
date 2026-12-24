import os
ROOT = os.environ.get('MACOS_BUILDER_ROOT', os.path.expanduser('~/.local/share/manage-macos/builder'))
import sys, importlib.util
spec = importlib.util.spec_from_file_location('fm', os.path.join(ROOT, '/OSX-KVM/fetch-macOS-v2.py'))
fm = importlib.util.module_from_spec(spec); spec.loader.exec_module(fm)
class A: verbose=False
s = fm.get_session(A())
for bid in ['Mac-7BA5B2D9E42DDD94','Mac-AA95B1DDAB278B95','Mac-27AD2F918AE68F61','Mac-E43C1C25D4880AD6']:
    for ost in ['default','latest']:
        try:
            info = fm.get_image_info(s, bid=bid, mlb='00000000000000000', diag=False, os_type=ost)
            print(bid, ost, {k:info.get(k) for k in ('AP','AU','AH','AT','CU','CH','CT')})
        except Exception as e:
            print(bid, ost, 'ERR', str(e)[:120])
