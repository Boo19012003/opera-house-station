"""Generate repeatable, *synthetic* two-level station data. DO NOT mistake it for real station mapping."""
import uuid
import math

from data_paths import data_path

NS=uuid.UUID('5c066c56-706e-4f10-af25-96a26c9640b2')

def uid(group,name): return str(uuid.uuid5(NS,f'{group}:{name}'))


def quote(s): return "'" + str(s).replace("'","''") + "'"


def point(p): return 'POINT Z (' + ' '.join(str(float(v)) for v in p) + ')'


def linestr(a,b): return 'LINESTRING Z (' + ','.join(' '.join(str(float(v)) for v in p) for p in (a,b)) + ')'


out=["-- SYNTHETIC DATA ONLY: a miniature example unrelated to real Opera House interior.",
"-- Explicitly optional: psql -U metro -d metro -f data/sql/03_seed_demo.sql",
"BEGIN;",]
source=uid('source','demo')
station=uid('station','DEMO_NAV')
level_g=uid('level','DEMO_G')
level_b1=uid('level','DEMO_B1')
space_g=uid('space','G_PUBLIC')
space_pub=uid('space','B1_PUBLIC')
space_paid=uid('space','B1_PAID')
con_stair=uid('connector','STAIRS_1')
con_lift=uid('connector','LIFT_1')

out += [
 f"INSERT INTO data_sources(id,title,source_type,evidence_quality,file_reference,notes) VALUES ('{source}','SYNTHETIC ROUTING EXAMPLE','SYNTHETIC','SYNTHETIC','SYNTHETIC_DEMO_NOT_REAL','Do not use for real wayfinding') ON CONFLICT(id) DO NOTHING;",
 f"INSERT INTO stations(id,code,name,local_origin,z_reference) VALUES ('{station}','DEMO_NAV','DEMO ONLY (NOT OPERA HOUSE)','Synthetic x-y origin','Synthetic ground=0m') ON CONFLICT(id) DO NOTHING;",
 f"INSERT INTO levels(id,station_id,code,sort_order,floor_z_m,verification_status,source_id) VALUES ('{level_g}','{station}','G',0,0,'SIMULATED','{source}'),('{level_b1}','{station}','B1',-1,-5,'SIMULATED','{source}') ON CONFLICT(id) DO NOTHING;",
]
for si,lev,code,zone,wkt in [
 (space_g,level_g,'G_PUBLIC','PUBLIC','POLYGON((0 0,12 0,12 10,0 10,0 0))'),
 (space_pub,level_b1,'B1_PUBLIC','PUBLIC','POLYGON((0 0,12 0,12 10,0 10,0 0))'),
 (space_paid,level_b1,'B1_PAID','PAID','POLYGON((12 0,20 0,20 10,12 10,12 0))')
]:
 out.append(f"INSERT INTO spaces(id,level_id,code,space_type,fare_zone,walkable_geom,operational_status,source_id) VALUES ('{si}','{lev}','{code}','CONCOURSE','{zone}',ST_GeomFromText('{wkt}',0),'OPEN','{source}') ON CONFLICT(id) DO NOTHING;")
for con,code,typ in [(con_stair,'DEMO_STAIR','STAIRS'),(con_lift,'DEMO_LIFT','ELEVATOR')]:
 out.append(f"INSERT INTO vertical_connectors(id,station_id,code,connector_type,width_m,operational_status,source_id) VALUES ('{con}','{station}','{code}','{typ}',1.8,'OPEN','{source}') ON CONFLICT(id) DO NOTHING;")
nodes={
 'G_START':(space_g,(1,1,0),'ENTRANCE'),
 'G_STAIR':(space_g,(5,1,0),'LANDING'),
 'G_LIFT':(space_g,(8,1,0),'LANDING'),
 'B1_STAIR':(space_pub,(5,1,-5),'LANDING'),
 'B1_LIFT':(space_pub,(8,1,-5),'LANDING'),
 'B1_HALL':(space_pub,(6,5,-5),'JUNCTION'),
 'B1_TICKET':(space_pub,(10,5,-5),'POI_ACCESS'),
 'B1_GATE_IN':(space_pub,(11.5,5,-5),'GATE'),
 'B1_GATE_OUT':(space_paid,(12.5,5,-5),'GATE'),
 'B1_PLATFORM':(space_paid,(17,5,-5),'POI_ACCESS'),
}
for name,(space,xyz,typ) in nodes.items():
 out.append(f"INSERT INTO nav_nodes(id,space_id,code,node_type,geom,source_id) VALUES ('{uid('node',name)}','{space}','{name}','{typ}',ST_GeomFromText('{point(xyz)}',0),'{source}') ON CONFLICT(id) DO NOTHING;")

edges=[]
def edge(name,a,b,typ='WALK',conn=None,cost=None,permission='NONE'):
 xyz1=nodes[a][1]; xyz2=nodes[b][1]
 dist=math.dist(xyz1,xyz2)
 edges.append((name,a,b,typ,conn,cost or round(dist,2),permission,xyz1,xyz2))

def both(name,a,b,typ='WALK',conn=None,cost=None):
 edge(name+'__FORWARD',a,b,typ,conn,cost)
 edge(name+'__BACKWARD',b,a,typ,conn,cost)

both('G_TO_STAIR','G_START','G_STAIR')
both('G_TO_LIFT','G_START','G_LIFT')
both('STAIR','G_STAIR','B1_STAIR','STAIRS',con_stair,10)
both('ELEVATOR','G_LIFT','B1_LIFT','ELEVATOR',con_lift,20)
both('B1_STAIR_HALL','B1_STAIR','B1_HALL')
both('B1_LIFT_HALL','B1_LIFT','B1_HALL')
both('B1_HALL_TICKET','B1_HALL','B1_TICKET')
both('B1_TICKET_GATE','B1_TICKET','B1_GATE_IN')
edge('GATE_ENTRY','B1_GATE_IN','B1_GATE_OUT','GATE',None,3,'VALID_TICKET')
edge('GATE_EXIT','B1_GATE_OUT','B1_GATE_IN','GATE',None,3,'NONE')
both('GATE_PLATFORM','B1_GATE_OUT','B1_PLATFORM')
for name,a,b,typ,conn,cost,permission,xyz1,xyz2 in edges:
 out.append(f"INSERT INTO nav_edges(id,code,from_node_id,to_node_id,connector_id,geom,edge_type,required_permission,operational_status,source_id) VALUES ('{uid('edge',name)}','DEMO_{name}','{uid('node',a)}','{uid('node',b)}',"+(f"'{conn}'" if conn else 'NULL')+f",ST_GeomFromText('{linestr(xyz1,xyz2)}',0),'{typ}','{permission}','OPEN','{source}') ON CONFLICT(id) DO NOTHING;")
 # From the source data we intentionally disable stair edges in STEP_FREE.
 for profile in ['DEFAULT','STEP_FREE']:
  allowed=not(profile=='STEP_FREE' and typ=='STAIRS')
  costval=str(round(cost,2)) if allowed else 'NULL'
  out.append(f"INSERT INTO edge_profiles(edge_id,profile_id,allowed,cost_seconds,cost_estimated) SELECT '{uid('edge',name)}',id,{'TRUE' if allowed else 'FALSE'},{costval},TRUE FROM routing_profiles WHERE code='{profile}' ON CONFLICT(edge_id,profile_id) DO NOTHING;")

# Synthetic POIs: one public ticket machine, one ticket-gated platform
for name,node,space,category,xyz in [
 ('Máy bán vé (DEMO)','B1_TICKET',space_pub,'TICKET_MACHINE',(10,5,-5)),
 ('Sân ga (DEMO)','B1_PLATFORM',space_paid,'PLATFORM',(17,5,-5))
]:
 poi=uid('poi',name)
 out.append(f"INSERT INTO pois(id,space_id,category_id,name,geom,operational_status,source_id) SELECT '{poi}','{space}',id,{quote(name)},ST_GeomFromText('{point(xyz)}',0),'OPEN','{source}' FROM poi_categories WHERE code='{category}' ON CONFLICT(id) DO NOTHING;")
 out.append(f"INSERT INTO poi_access_nodes(poi_id,node_id,is_primary,approach_label) VALUES ('{poi}','{uid('node',node)}',TRUE,'DEMO access node') ON CONFLICT(poi_id,node_id) DO NOTHING;")
out.append('COMMIT;')
path=data_path('sql/03_seed_demo.sql')
path.write_text('\n'.join(out)+'\n',encoding='utf-8')
print(path)
print('START_NODE_ID',uid('node','G_START'))
print('TICKET_POI_ID',uid('poi','Máy bán vé (DEMO)'))
print('PLATFORM_POI_ID',uid('poi','Sân ga (DEMO)'))
print('STAIR_CLOSURE_TEST_EDGE',uid('edge','STAIR__FORWARD'))
