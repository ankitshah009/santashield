import { defineConfig, globalIgnores } from 'eslint/config'
import web from 'eslint-config-next/core-web-vitals'
import typescript from 'eslint-config-next/typescript'
export default defineConfig([...web, ...typescript, globalIgnores(['.next/**', 'next-env.d.ts'])])
