"""Real ARM64 image smoke, invoked in an offline container by CI."""
import json
from pathlib import Path
import sys
sys.path.insert(0,'/app')
from server import Store
from semantic_managed import start_semantic
from mcp_server import MemoryTools,ToolError

def main():
    store=Store(Path('/data')/'memory.sqlite3')
    for project in ('fixture','other'):store.add_project({'slug':project,'name':project})
    ids={}
    for project in ('fixture','other'):
        for key,title in [('kernel','Linux kernel compilation and device drivers'),('backup','SQLite database backup and restore')]:
            ids[(project,key)]=store.add(dict(project=project,kind='note',status='reported',title=title,body=title))['id']
    service,state=start_semantic('/data')
    assert state=='configured',state
    assert service.run('index',{'project':'fixture'})['indexed']==2
    result=service.run('search',{'project':'fixture','query':'Компиляция ядра Linux и драйверов устройств'})
    assert result['rows'][0]['id']==ids[('fixture','kernel')]
    assert all(r['project']=='fixture' for r in result['rows'])
    tools=MemoryTools(store,['fixture'],semantic_service=service)
    found=tools.call('search_semantic',{'project':'fixture','query':'Компиляция ядра Linux и драйверов устройств'})
    assert found['rows'][0]['id']==ids[('fixture','kernel')]
    try:tools.call('search_semantic',{'project':'other','query':'kernel'})
    except ToolError:pass
    else:raise AssertionError('Cross-project MCP access')
    print(json.dumps({'state':state,'offline_container':True,'indexed':2,'top1':True,'mcp_top1':True}))
if __name__=='__main__':main()
