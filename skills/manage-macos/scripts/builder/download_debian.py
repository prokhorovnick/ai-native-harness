import sys, urllib.request, shutil, os
sys.path.insert(0,'/root/macos/os')
import os_cloud as oc
deb=next(i for i in oc.call('GET','image','/v2/images?limit=500')['images'] if i['name']=='Debian-13-amd64')
u=oc.endpoint('image')+'/v2/images/'+deb['id']+'/file'
req=urllib.request.Request(u, headers={'X-Auth-Token': oc.token()})
with urllib.request.urlopen(req, timeout=120) as r, open('/root/macos/debian.qcow2','wb') as f:
    shutil.copyfileobj(r,f,length=16*1024*1024)
print('downloaded', os.path.getsize('/root/macos/debian.qcow2'))
