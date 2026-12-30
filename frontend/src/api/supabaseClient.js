import { createClient } from '@supabase/supabase-js';

let cached = null;
let cachedKey = null;

export function getSupabaseClient(config) {
  if (!config || config.mode !== 'supabase' || !config.supabase_url || !config.supabase_anon_key) {
    return null;
  }
  const key = `${config.supabase_url}:${config.supabase_anon_key}`;
  if (!cached || cachedKey !== key) {
    cached = createClient(config.supabase_url, config.supabase_anon_key);
    cachedKey = key;
  }
  return cached;
}
