import type { NextConfig } from 'next'
const config: NextConfig = {
  poweredByHeader: false,
  devIndicators: false,
  turbopack: { root: process.cwd() },
  outputFileTracingIncludes: {
    '/*': ['./fixtures/**/*', './static-assets/**/*'],
  },
}
export default config
