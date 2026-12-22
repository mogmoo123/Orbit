import {defineConfig} from 'vite'

export default defineConfig({
  server:{
    host:'127.0.0.1',
    proxy:{'/api':{target:'http://127.0.0.1:7843',changeOrigin:true}},
  },
  build:{
    rollupOptions:{
      output:{
        manualChunks(id){
          if(id.includes('@codemirror') || id.includes('@lezer') || id.includes('style-mod'))return 'editor'
          if(/node_modules\/(react-dom|react|scheduler)\//.test(id))return 'react'
        }
      }
    }
  }
})
