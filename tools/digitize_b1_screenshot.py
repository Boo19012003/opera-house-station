#!/usr/bin/env python3
"""Extract the USER-ANNOTATED B1 walkable zones from Screenshot (435).webp.

This is a raster-derived REVIEW geometry, not a surveyed as-built plan.
Reference axes on screenshot: grid 0->19 = 190 m, OD->OA = 26.675 m.
By convention X grows along grid 0->19, Y grows from OD towards OA.
DO NOT interpret local X/Y as WGS84 coordinates or assign a real Z here.

Input is the screenshot file supplied by the user. Only two pale fills are
classified, NOT QGIS layer names, architectural symbols, stairs, gates, etc.
Do not infer pass-through edges at boundaries of PUBLIC/PAID zones.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from shapely.geometry import Polygon, mapping
from shapely.validation import explain_validity

from data_paths import DataPathError, data_path, input_path

COLORS = {
    'PUBLIC': np.array([204, 231, 247], dtype=np.int16),
    'PAID': np.array([206, 239, 221], dtype=np.int16),
}
# Grid intersections estimated at pixel positions in the 1920x1080 screenshot.
CALIBRATION = {
    'pixel_x_axis_0': 421.0, 'pixel_x_axis_19': 1628.0, 'x_axis_distance_m': 190.0,
    'pixel_y_axis_OD': 477.0, 'pixel_y_axis_OA': 646.5, 'y_axis_distance_m': 26.675,
}
# Content of the screenshot map. Avoid classifying UI swatches.
ROI = (175, 190, 1681, 900)
MIN_HOLE_PX2 = 60  # preserve clearly visible interior pillar/column exclusions
EPSILON_PX = 1.5  # contour approximation; about 0.24 m in local units


def xy_from_pixel(pt: tuple[float, float]) -> list[float]:
    sx = (CALIBRATION['pixel_x_axis_19']-CALIBRATION['pixel_x_axis_0']) / CALIBRATION['x_axis_distance_m']
    sy = (CALIBRATION['pixel_y_axis_OA']-CALIBRATION['pixel_y_axis_OD']) / CALIBRATION['y_axis_distance_m']
    return [round((float(pt[0])-CALIBRATION['pixel_x_axis_0']) / sx, 4),
            round((float(pt[1])-CALIBRATION['pixel_y_axis_OD']) / sy, 4)]


def rgb_masks(image: np.ndarray) -> dict[str,np.ndarray]:
    r, g, b = [image[:,:,i].astype(np.int16) for i in range(3)]
    # Compared to exact QGIS fill RGB, accommodate antialiasing/compression.
    # Channel relationships avoid white background, architectural black lines,
    # yellow stairs and orange obstacles.
    blue = (b-r>25) & (b-g>7) & (g-r>13) & (r>170) & (r<240) & (b>228) & (g<252)
    green = (g-r>22) & (g-b>11) & (b-r>6) & (r>175) & (g>222) & (g<252)
    xmin,ymin,xmax,ymax=ROI
    keep=np.zeros(r.shape,dtype=bool)
    keep[ymin:ymax, xmin:xmax]=True
    return {'PUBLIC': (blue & keep).astype(np.uint8),
            'PAID': (green & keep).astype(np.uint8)}


def dominant_mask(mask: np.ndarray) -> np.ndarray:
    count, labelled, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if count < 2: raise ValueError('No filled region detected')
    main=1+int(np.argmax(stats[1:,cv2.CC_STAT_AREA]))
    return (labelled==main).astype(np.uint8)


def trace_polygon(mask: np.ndarray, keep_holes: bool) -> tuple[Polygon,int,list[Polygon]]:
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None: raise ValueError('No contour')
    hie=hierarchy[0]
    index=max([i for i,h in enumerate(hie) if h[3]==-1], key=lambda i:cv2.contourArea(contours[i]))

    def ring(contour):
        pts=cv2.approxPolyDP(contour,EPSILON_PX,True).reshape(-1,2)
        out=[xy_from_pixel(tuple(p)) for p in pts]
        if out[0]!=out[-1]:out.append(out[0])
        return out

    shell=ring(contours[index])
    holes=[];excluded=[]
    if keep_holes:
        for child_index,h in enumerate(hie):
            if h[3]!=index or cv2.contourArea(contours[child_index]) < MIN_HOLE_PX2:
                continue
            hole=ring(contours[child_index]);holes.append(hole)
            excluded.append(Polygon(hole))
    polygon=Polygon(shell, holes)
    if not polygon.is_valid:
        raise ValueError(f'Invalid traced polygon: {explain_validity(polygon)}')
    if polygon.is_empty or polygon.area<=0:raise ValueError('Empty polygon')
    return polygon, len(holes), excluded


def create_preview(raw: np.ndarray, masks:dict[str,np.ndarray], out_path: Path):
    image=raw.copy()
    for label,rgb in [('PUBLIC',(18,119,231)), ('PAID',(24,155,80))]:
        mask=masks[label].astype(bool)
        image[mask]=(0.54*image[mask]+0.46*np.array(rgb)).astype(np.uint8)
        contours,_=cv2.findContours(masks[label],cv2.RETR_TREE,cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(image,contours,-1,(13,91,215) if label=='PUBLIC' else (17,115,55),2)
    cv2.putText(image,'B1 PUBLIC - un-ticketed', (465,715), cv2.FONT_HERSHEY_SIMPLEX,0.65,(30,60,110),2,cv2.LINE_AA)
    cv2.putText(image,'B1 PAID - after fare gates', (890,555), cv2.FONT_HERSHEY_SIMPLEX,0.65,(15,100,54),2,cv2.LINE_AA)
    cv2.putText(image,'PHOTO TRACING - REVIEW / NOT SURVEY-ACCURATE', (590,205), cv2.FONT_HERSHEY_SIMPLEX,0.7,(10,70,160),2,cv2.LINE_AA)
    # Crop to map canvas; annotate grid calibration in remaining white bottom.
    output=Image.fromarray(image).crop((160,175,1680,995))
    output.save(out_path)


def go(source: Path, out: Path):
    source = input_path(source)
    out = input_path(out)
    with Image.open(source) as image:
        raw = np.array(image.convert('RGB'))
    if raw.shape[:2]!=(1080,1920):
        raise ValueError('Expected the original 1920 x 1080 Screenshot (435).webp; calibration invalid for other sizes')
    masks={k:dominant_mask(m) for k,m in rgb_masks(raw).items()}
    public,hole_count,excluded=trace_polygon(masks['PUBLIC'],keep_holes=True)
    paid,paid_holes,_=trace_polygon(masks['PAID'],keep_holes=False)
    overlap=public.intersection(paid).area
    if overlap>0.20:
        raise ValueError(f'PUBLIC and PAID geometry overlap excessively: {overlap:.4f} m2')
    if overlap>0:
        public=public.difference(paid)
        if public.geom_type!='Polygon':
            raise ValueError('Subtracting PAID produced a disconnected PUBLIC area')
    out.mkdir(parents=True,exist_ok=True)
    entries=[
        {'code':'B1_PUBLIC_SCREENSHOT435','space_type':'CONCOURSE', 'fare_zone':'PUBLIC',
         'operational_status':'OPEN','rings':[[list(pt) for pt in ring.coords] for ring in [public.exterior,*public.interiors]]},
        {'code':'B1_PAID_SCREENSHOT435','space_type':'CONCOURSE','fare_zone':'PAID',
         'operational_status':'OPEN','rings':[[list(pt) for pt in ring.coords] for ring in [paid.exterior,*paid.interiors]]},
    ]
    payload={'station_code':'OPERA_HOUSE','level_code':'B1',
             'source_file_reference':'Screenshot (435).webp',
             'spaces':entries,'obstacles':[]}
    data_path(out/'b1_geometry_screenshot435.json').write_text(json.dumps(payload,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    features=[{'type':'Feature','properties':{'code':entry['code'],'fare_zone':entry['fare_zone'],
               'source':'Screenshot (435).webp','geometry_status':'PRELIMINARY_SCREENSHOT',
               'operational_status':'OPEN_IN_USER_MARKED_MAP_NOT_LIVE_VERIFIED',
               'area_m2_approx':round(polygon.area,2)},'geometry':mapping(polygon)}
              for entry,polygon in zip(entries,[public,paid])]
    data_path(out/'b1_walkable_review.geojson').write_text(json.dumps({'type':'FeatureCollection','features':features},indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    columns=[{'type':'Feature','properties':{'code':f'EXCLUSION_{i:02d}', 'source':'Color hole in Screenshot (435).webp',
                 'status':'CANDIDATE_ONLY_NEEDS_REVIEW', 'height_m':None},'geometry':mapping(poly)}
             for i,poly in enumerate(excluded,1)]
    data_path(out/'b1_column_holes_review.geojson').write_text(json.dumps({'type':'FeatureCollection','features':columns},indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    create_preview(raw,masks,data_path(out/'b1_digitized_review.png'))
    report={'source_image':source.name,'source_type':'QGIS screenshot annotated by user',
            'coordinate_reference':'station local XY metres, SRID 0 (NOT WGS84)',
            'calibration':CALIBRATION, 'classification':{'blue':'PUBLIC waiting/ticketing', 'green':'PAID after fare gates'},
            'status':'PRELIMINARY geometry, not surveyed, no gate edges inferred',
            'zones':{zone:{'area_m2_approx':round(poly.area,2),'bounds_xy_m':list(map(lambda v:round(v,3),poly.bounds)),
                'ring_vertices':len(poly.exterior.coords),'interior_exclusions':len(poly.interiors),
                'valid_polygon':poly.is_valid}
                for zone,poly in [('PUBLIC',public),('PAID',paid)]},
            'excluded_column_candidates':hole_count,
            'intersection_area_m2':round(public.intersection(paid).area,6),
            'screenshots_may_have_rescaling_errors':'Use original QGIS vector or CAD for final geometry',
            'notes':['No coordinates for fare gates, stairs, lifts or POIs inferred',
                     'No routing edges constructed between PUBLIC and PAID',
                     'B1 elevation unknown: front-end may preview at Z=0 but graph routing is disabled until verified',
                     'Hole polygons represent visible gaps/column footprints and require verification before classifying as structural obstacles',
                     'OPEN signifies intended walkable zone in annotated screenshot, not a live operations guarantee']}
    data_path(out/'b1_digitization_metrics.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    print(json.dumps(report['zones'],indent=2))
    print('Excluded column footprints:',hole_count,'Intersection m2:',overlap)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('image',type=Path,help='Original 1920x1080 Screenshot (435).webp')
    parser.add_argument('--out',type=Path,default=Path('data/b1_digitized'))
    args=parser.parse_args()
    try:
        go(args.image,args.out)
    except DataPathError as exc:
        parser.error(str(exc))

if __name__=='__main__':main()
