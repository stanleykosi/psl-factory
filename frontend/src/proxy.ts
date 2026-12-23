import { NextResponse, type NextRequest } from 'next/server';

export function contentPolicy(nonce: string, development: boolean) {
  return [
    "default-src 'self'", "object-src 'none'", "base-uri 'self'", "frame-ancestors 'none'", "form-action 'self'",
    "script-src 'self' 'nonce-" + nonce + "' 'strict-dynamic' 'wasm-unsafe-eval'" + (development ? " 'unsafe-eval'" : ''),
    "script-src-attr 'none'", "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob:",
    "font-src 'self'", "media-src 'self' blob:", "worker-src 'self' blob:", "frame-src 'self' blob:",
    "connect-src 'self' blob:" + (development ? ' ws: wss:' : ''),
  ].join('; ');
}

export function proxy(request: NextRequest) {
  const nonce = Buffer.from(crypto.randomUUID()).toString('base64');
  const policy = contentPolicy(nonce, process.env.NODE_ENV === 'development');
  const headers = new Headers(request.headers);
  headers.set('x-nonce', nonce);
  headers.set('Content-Security-Policy', policy);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set('Content-Security-Policy', policy);
  response.headers.set('Cache-Control', 'private, no-store');
  return response;
}

export const config = { matcher: ['/((?!api/|_next/static/|_next/image|voice-en-v1/|favicon.ico).*)'] };
