type HostEntry = { readonly hostname: string }

export type HostForAllowedHosts = {
  readonly bindings?: {
    readonly [internalPort: number]:
      | {
          readonly addresses?: { readonly effective?: readonly HostEntry[] }
          readonly interfaces?: {
            readonly [id: string]:
              | {
                  readonly addressInfo?: {
                    readonly hostnames?: readonly HostEntry[]
                  }
                }
              | undefined
          }
        }
      | undefined
  }
} | null

// Always allowed by backend/security_headers.py (LOCAL_NAMES), so they are
// omitted here: a host with only loopback addresses leaves the setting unset
// until its real addresses arrive, and the startup log doesn't list them twice.
const LOCAL_NAMES = new Set(['127.0.0.1', 'localhost', '[::1]'])

/**
 * Normalizes one hostname from StartOS into the form backend/security_headers.py
 * reads from BTCTX_ALLOWED_HOSTS: lowercase ASCII (punycode for non-ASCII
 * domains), canonical bracketed IPv6 without a zone id, and no trailing dot.
 * Returns null for loopback names or anything that is not a bare host.
 */
export function normalizeHostname(raw: string): string | null {
  const trimmed = raw.trim().replace(/\.+$/, '')
  if (!trimmed || /[\s/@?#\\,]/.test(trimmed)) return null

  let candidate = trimmed
  if (trimmed.startsWith('[') && trimmed.endsWith(']')) {
    candidate = `[${trimmed.slice(1, -1).split('%')[0]}]`
  } else if (trimmed.indexOf(':') !== trimmed.lastIndexOf(':')) {
    candidate = `[${trimmed.split('%')[0]}]`
  }

  let parsed: URL
  try {
    parsed = new URL(`http://${candidate}`)
  } catch {
    return null
  }
  if (
    parsed.pathname !== '/' ||
    parsed.port !== '' ||
    parsed.username !== '' ||
    parsed.password !== '' ||
    parsed.search !== '' ||
    parsed.hash !== ''
  ) {
    return null
  }
  const host = parsed.hostname.replace(/\.+$/, '')
  if (!host || LOCAL_NAMES.has(host)) return null
  return host
}

/**
 * Sorted, deduplicated comma-separated BTCTX_ALLOWED_HOSTS value from the
 * enabled addresses of the service's Web UI binding. Returns an empty string
 * when no non-local address is present so the app leaves the check off instead
 * of locking the owner out.
 */
export function allowedHostsFromHost(
  host: HostForAllowedHosts,
  internalPort: number,
  interfaceId: string,
): string {
  const binding = host?.bindings?.[internalPort]
  const entries =
    binding?.interfaces?.[interfaceId]?.addressInfo?.hostnames ??
    binding?.addresses?.effective ??
    []
  const names = new Set<string>()
  for (const entry of entries) {
    const normalized = normalizeHostname(entry.hostname)
    if (normalized) names.add(normalized)
  }
  return [...names].sort().join(',')
}
