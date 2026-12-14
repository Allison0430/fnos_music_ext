const cloudPrefix = "☁️ ";
const savesUrl = new URL("../../api/v1/fnmusic-ext/playlist-saves/", import.meta.url);

function updatePage(page, trackId) {
  if (!Array.isArray(page?.tracks)) return page;
  let changed = false;
  const tracks = page.tracks.map((track) => {
    if (track.id !== trackId || !track.title?.startsWith(cloudPrefix)) return track;
    changed = true;
    const title = track.title.slice(cloudPrefix.length);
    return {
      ...track,
      title,
      filename: track.filename === track.title ? title : track.filename,
    };
  });
  return changed ? { ...page, tracks } : page;
}

function updatePlaylist(data, trackId) {
  if (!Array.isArray(data?.pages)) return updatePage(data, trackId);
  const pages = data.pages.map((page) => updatePage(page, trackId));
  return pages.some((page, index) => page !== data.pages[index])
    ? { ...data, pages }
    : data;
}

async function readSaveEvents(response, onSave) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) return;
      buffer += value;
      let boundary;
      while ((boundary = buffer.indexOf("\n\n")) !== -1) {
        const message = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const prefix = "event: track-saved\ndata: ";
        if (message.startsWith(prefix)) await onSave(JSON.parse(message.slice(prefix.length)));
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

export function usePlaylistCloudRefresh(useEffect, queryClient, playlistId, detail, trackPages) {
  const tracks = detail ? [detail, ...(trackPages ?? [])].flatMap((page) => page.tracks) : [];
  const ids = [...new Set(tracks.map(({ id }) => id).filter((id) => /^[a-f0-9]{32}$/.test(id)))]
    .sort()
    .join(",");
  const hasCloud = tracks.some((track) => track.title?.startsWith(cloudPrefix));

  useEffect(() => {
    if (!playlistId || !ids || !hasCloud) return;
    const controller = new AbortController();
    const { signal } = controller;
    const subscribedIds = ids.split(",");
    const wanted = new Set(subscribedIds);
    const seen = new Set();
    const filter = {
      predicate: ({ queryKey }) => queryKey[0] === "playlists"
        && queryKey[2] === playlistId
        && ["detail", "track-pages", "track-page"].includes(queryKey[1]),
    };
    let retryDelay = 1000;
    let retry;

    async function checkSaved({ eventId, trackId }) {
      if (signal.aborted || !wanted.has(trackId) || seen.has(eventId)) return;
      const queries = queryClient.getQueriesData(filter);
      if (!queries.some(([, data]) => updatePlaylist(data, trackId) !== data)) return;
      const url = new URL("status", savesUrl);
      url.searchParams.set("track_id", trackId);
      url.searchParams.set("event_id", eventId);
      const response = await fetch(url, { signal, cache: "no-store" });
      if (!response.ok) throw new Error("Unable to check saved track");
      const { readable } = await response.json();
      if (signal.aborted) return;
      seen.add(eventId);
      if (seen.size > 512) seen.delete(seen.values().next().value);
      if (!readable) return;
      for (const [key, data] of queryClient.getQueriesData(filter)) {
        const updated = updatePlaylist(data, trackId);
        if (updated !== data) queryClient.setQueryData(key, updated);
      }
    }

    async function subscribe() {
      try {
        const response = await fetch(new URL("events", savesUrl), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(subscribedIds),
          signal,
          cache: "no-store",
        });
        if (response.status === 401 || response.status === 403
            || response.status === 400 || response.status === 413) return;
        if (response.ok && response.headers.get("Content-Type")?.startsWith("text/event-stream")) {
          const connected = Date.now();
          await readSaveEvents(response, checkSaved);
          if (Date.now() - connected > 30000) retryDelay = 1000;
        }
      } catch {
        // Replay recent save events when the stream reconnects.
      }
      if (!signal.aborted) {
        retry = setTimeout(subscribe, retryDelay);
        retryDelay = Math.min(retryDelay * 2, 30000);
      }
    }

    subscribe();
    return () => {
      clearTimeout(retry);
      controller.abort();
    };
  }, [queryClient, playlistId, ids, hasCloud]);
}
