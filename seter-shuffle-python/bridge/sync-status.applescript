-- sync-status.applescript (SeTeR Shuffle, Python experimental core)
--
-- SAFETY NOTES (this script is read-only, like dump-library):
--  * READ-ONLY: this script never deletes, creates, duplicates, or
--    otherwise modifies anything in Music. It only reads the cloud
--    status of tracks and prints one JSON object to stdout. The
--    only write is that printed line. Nothing is written to disk.
--  * A playlist name is resolved by a filtered lookup, never by a
--    bare name reference: zero matches is an error, more than one
--    match is refused as ambiguous, exactly one is used. Counting
--    the wrong playlist would otherwise silently report the wrong
--    sync state.
--  * `cloud status` is read in one bulk read for the whole list,
--    and the counts are computed from that list, so a track cannot
--    be counted twice or skipped by a mid-read change. Only counts
--    are printed, never track names or IDs, so no library content
--    leaves Music in the output.
--  * The enum values are compared, never stringified: `waiting`
--    and `uploading` are counted as pending, `unknown` is counted
--    separately, and every other definite state (matched,
--    uploaded, purchased, ineligible, removed, duplicate, error)
--    counts as synced. If the bulk read itself fails, the script
--    errors out instead of printing a made-up zero.
--
-- Usage:
--   osascript sync-status.applescript [playlist-name]
-- With no playlist name, the whole library is checked. With a
-- name, only that playlist's songs are checked.
--
-- Output (one JSON object on stdout, numbers and booleans only):
--   {"icloud_library": true, "total": 3224, "pending": 5,
--    "waiting": 3, "uploading": 2, "unknown": 10, "synced": 3209}
-- pending = waiting + uploading. synced = matched / uploaded /
-- purchased / ineligible / removed / duplicate / error, i.e.
-- everything with a definite cloud state that is not still
-- waiting to go up. unknown = cloud status unknown.
-- icloud_library is true when at least one track has a definite
-- cloud state or is waiting/uploading (iCloud Music Library has
-- data for this library); false when every track is unknown,
-- which is what an iCloud Music Library that is off looks like;
-- null when the library is empty and there is nothing to tell
-- from. The caller treats false as "skip the sync bar", never
-- as "synced".
--
-- Why this is the signal: Music exposes no "sync in progress"
-- flag to scripting, so the pending count (tracks still waiting
-- to upload or uploading) is the measurable part of "is the
-- library synced". Playlist-order sync has no direct signal, so
-- the caller also waits one short settle window after the
-- pending count hits zero before it calls the library synced.
--
-- UNVERIFIED ON A MAC (see BRIDGE-SAFETY.md): the `cloud status`
-- enum values and the bulk read of them. The Python polling and
-- progress-bar logic was tested here against canned JSON; this
-- script was not, because this machine has no Music app or
-- osascript.

on run argv
	set playlistName to ""
	if (count of argv) > 0 then set playlistName to item 1 of argv

	tell application "Music"
		if playlistName is "" then
			set sourcePl to library playlist 1
		else
			set matches to every playlist whose name is playlistName
			if (count of matches) is 0 then
				error "sync-status: no playlist named \"" & playlistName & "\"" number 1
			else if (count of matches) > 1 then
				error "sync-status: refusing: " & (count of matches) & " playlists are named \"" & playlistName & "\"; refusing to guess which one you mean. Rename one of them and re-run." number 1
			else
				set sourcePl to item 1 of matches
			end if
		end if
		try
			set libStatus to cloud status of every track of sourcePl whose media kind is song
		on error errMsg number errNum
			error "sync-status: could not read cloud status (" & errMsg & ")" number errNum
		end try
		set totalCount to count of libStatus
		set waitingCount to 0
		set uploadingCount to 0
		set unknownCount to 0
		repeat with st in libStatus
			if st is waiting then
				set waitingCount to waitingCount + 1
			else if st is uploading then
				set uploadingCount to uploadingCount + 1
			else if st is unknown then
				set unknownCount to unknownCount + 1
			end if
		end repeat
		set syncedCount to totalCount - waitingCount - uploadingCount - unknownCount
		if totalCount is 0 then
			set icloudText to "null"
		else if (waitingCount + uploadingCount + syncedCount) > 0 then
			set icloudText to "true"
		else
			set icloudText to "false"
		end if
		return "{\"icloud_library\": " & icloudText & ", \"total\": " & totalCount & ", \"pending\": " & (waitingCount + uploadingCount) & ", \"waiting\": " & waitingCount & ", \"uploading\": " & uploadingCount & ", \"unknown\": " & unknownCount & ", \"synced\": " & syncedCount & "}"
	end tell
end run
