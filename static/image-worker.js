import {makeImages} from './local-image.js';
self.onmessage=async ({data})=>{try{const result=await makeImages(data.files,data.options,(i,n,name,error)=>self.postMessage({type:'progress',i,n,name,error}));self.postMessage({type:'done',...result})}catch(e){self.postMessage({type:'error',error:e.message})}};
