/// <reference types="vite/client" />

interface ImportMetaEnv {
  /**
   * Where the API is, when it is not this site's own `/api`: the serverless
   * deployment's API Gateway URL ending in `/api`. Unset everywhere else.
   */
  readonly VITE_API_BASE?: string;
}
