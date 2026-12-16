/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Commit of this build, set by Cloudflare Workers Builds; undefined in a local build. */
  readonly VITE_SOURCE_COMMIT?: string
}

declare module 'zenn-content-css'
