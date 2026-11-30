import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({plugins:[react()],server:{proxy:{'/api':'http://127.0.0.1:8092','/branding':'http://127.0.0.1:8092'}},build:{chunkSizeWarningLimit:700}});
