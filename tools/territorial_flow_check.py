import os,sys,json,gzip
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE']='config.settings.territorial_qa';os.environ['DB_ENGINE']='sqlite'
import django;django.setup()
import numpy as np
from affine import Affine
from pyproj import Transformer
from apps.territorial.models import AnalysisJob
from apps.territorial.terrain import artifact_path
job=next(j for j in AnalysisJob.objects.filter(kind='HYDROLOGY',status='COMPLETED') if j.result.get('hydrology_products_version',0)>=6)
arrays=np.load(artifact_path(f'jobs/{job.pk}/analysis.npz'))
transform=Affine(*arrays['transform'][:6]); inverse=~transform
project=Transformer.from_crs('EPSG:4326','EPSG:32719',always_xy=True)
with gzip.open(artifact_path(f'jobs/{job.pk}/result.json.gz'),'rt',encoding='utf-8') as h: result=json.load(h)
rows,cols=arrays['filled'].shape;downstream=arrays['downstream'];wrong=0;edges=0
for feature in result['layers']['streams']['features']:
 indices=[]
 for point in feature['geometry']['coordinates']:
  x,y=project.transform(*point[:2]);c,r=inverse*(x,y)
  indices.append(round(r-.5)*cols+round(c-.5))
 for a,b in zip(indices,indices[1:]):
  edges+=1
  if downstream[a]!=b:wrong+=1
assert wrong==0,(wrong,edges)
flat=arrays['dem'].ravel()
active=np.flatnonzero(downstream>=0)
uphill=int(np.count_nonzero(flat[downstream[active]]>flat[active]))
assert uphill==0,uphill
paths=result['layers']['flowpaths']['features']
from shapely.geometry import shape,Point
water=[shape(f['geometry']) for f in result['layers']['waterbodies']['features']]
arrivals=0
for feature in paths:
 coords=feature['geometry']['coordinates']
 assert all(b[2]<=a[2] for a,b in zip(coords,coords[1:]))
 indices=[]
 for point in coords:
  x,y=project.transform(*point[:2]);c,r=inverse*(x,y)
  indices.append(round(r-.5)*cols+round(c-.5))
 assert all(downstream[a]==b for a,b in zip(indices,indices[1:]))
 assert downstream[indices[-1]]<0
 if feature['properties']['destination_type']=='waterbody':
  assert any(g.covers(Point(coords[-1][:2])) for g in water)
  arrivals+=1
assert arrivals==result['summary']['paths_to_water']
assert arrivals>0,'No se comprobó ninguna llegada real a agua'

assert result['summary']['cells']==result['summary']['outlet_total_cells']
assert all(f['properties']['value'] in [1,2,3,4] for f in result['layers']['accumulation']['features'])
assert all(f['properties']['value'] in [1,2,3] for f in result['layers']['depressions']['features'])
report={'job':str(job.pk),'directed_reaches':len(result['layers']['streams']['features']),'checked_D8_edges':edges,'wrong_edges':wrong,'all_raster_edges_checked':len(active),'uphill_edges':uphill,'continuous_paths':len(paths),'paths_to_mapped_water':arrivals,'water_polygons':len(water),'all_paths_follow_D8_and_end_at_terminal':True,'mass_conservation':True,'accumulation_polygons':len(result['layers']['accumulation']['features']),'depression_polygons':len(result['layers']['depressions']['features'])}
(ROOT/'artifacts/territorial/flow-direction-results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report))
