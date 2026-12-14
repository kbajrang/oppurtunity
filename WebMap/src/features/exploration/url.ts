export type UrlValidation = { ok: true; url: string; domain: string } | { ok: false; error: string }

export function validateWebsiteUrl(input: string): UrlValidation {
  const value = input.trim()
  if (!value) return { ok: false, error: 'Enter a website address to get started.' }
  if (/\s/.test(value)) return { ok: false, error: 'Remove spaces from the website address.' }
  const withScheme = /^[a-z][a-z\d+.-]*:\/\//i.test(value) ? value : `https://${value}`
  let parsed: URL
  try { parsed = new URL(withScheme) } catch { return { ok: false, error: 'That address doesn’t look right. Try example.org.' } }
  if (!['http:', 'https:'].includes(parsed.protocol)) return { ok: false, error: 'Use a website address starting with http:// or https://.' }
  if (!parsed.hostname || !parsed.hostname.includes('.') || parsed.hostname.startsWith('.') || parsed.hostname.endsWith('.')) return { ok: false, error: 'Enter a complete website domain, such as example.org.' }
  if (parsed.username || parsed.password) return { ok: false, error: 'Website addresses containing login credentials aren’t supported.' }
  parsed.hash = ''
  return { ok: true, url: parsed.toString(), domain: parsed.hostname }
}
