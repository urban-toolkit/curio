import React from 'react';
import type {Tile} from './types';
const renderedImages=new WeakMap<object,string>();
export function imageDataUrl(tile:Tile):string{
 const resource=tile.resources.image;
 if(typeof resource.displayUrl==='string'&&resource.displayUrl.startsWith('data:image/png;base64,'))return resource.displayUrl;
 const cached=renderedImages.get(resource);if(cached)return cached;
 if(typeof document==='undefined')return '';
 const canvas=document.createElement('canvas');canvas.width=tile.grid.width;canvas.height=tile.grid.height;
 const ctx=canvas.getContext('2d');if(!ctx)return '';
 const pixels=ctx.createImageData(canvas.width,canvas.height);let at=0;
 for(const row of tile.resources.image.values)for(const rgb of row){pixels.data[at++]=rgb[0];pixels.data[at++]=rgb[1];pixels.data[at++]=rgb[2];pixels.data[at++]=255;}
 ctx.putImageData(pixels,0,0);const url=canvas.toDataURL();renderedImages.set(resource,url);return url;
}
export function useTileImage(tile:Tile|undefined){return React.useMemo(()=>tile?imageDataUrl(tile):'',[tile?.sourceHash]);}
