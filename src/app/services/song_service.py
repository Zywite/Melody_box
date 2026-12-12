"""Song service: persistence operations for Song entities."""

import os
import uuid

from sqlalchemy.orm import Session, defer

from app.core.constants import DEFAULT_SONGS_PAGE_SIZE, SEARCH_DEFAULT_LIMIT
from app.models import Song


class SongService:
    """Static methods for creating, reading, searching, and deleting songs."""

    @staticmethod
    def create_song(
        db: Session,
        title: str,
        artist: str,
        file_path: str,
        duration: float,
        album: str | None = None,
        media_type: str = "audio",
    ) -> tuple[Song, bool]:
        """Create and persist a new song row.

        FFT analysis is NOT triggered here; callers (upload routes) enqueue
        an arq job when Redis is available.

        Returns:
            A tuple of (newly created Song, fft_enqueued_flag). The boolean
            is always False; it remains part of the signature for backward
            compatibility with older callers.
        """
        db_song = Song(
            id=str(uuid.uuid4()),
            title=title,
            artist=artist,
            album=album,
            duration=duration,
            file_path=file_path,
            media_type=media_type,
        )
        db.add(db_song)
        db.commit()
        db.refresh(db_song)
        return db_song, False

    @staticmethod
    def get_song(db: Session, song_id: str, include_fft: bool = False) -> Song | None:
        """Look up a song by primary key.

        By default ``fft_data`` is deferred so metadata/streaming lookups do
        not load the multi-hundred-KB spectrogram payload from the database.

        Returns:
            The matching Song row, or None if no song has that id.
        """
        query = db.query(Song)
        if not include_fft:
            query = query.options(defer(Song.fft_data))
        return query.filter(Song.id == song_id).first()

    @staticmethod
    def get_all_songs(db: Session, skip: int = 0, limit: int = DEFAULT_SONGS_PAGE_SIZE) -> list[Song]:
        """Return a slice of songs ordered by their insertion order.

        Defers ``Song.fft_data`` so listing the library stays fast regardless
        of how many tracks have precomputed spectrograms.

        Args:
            skip: Number of rows to skip (offset).
            limit: Maximum number of rows to return.

        Returns:
            A list of Song rows; empty if there are no songs.
        """
        return db.query(Song).options(defer(Song.fft_data)).offset(skip).limit(limit).all()

    @staticmethod
    def search_songs(
        db: Session,
        query: str,
        skip: int = 0,
        limit: int = SEARCH_DEFAULT_LIMIT,
    ) -> list[Song]:
        """Case-insensitive substring search over title, artist, and album.

        Args:
            query: Search string. The leading ``%`` wildcard means this
                always scans the full table; pagination caps the cost.
            skip: Number of rows to skip.
            limit: Maximum number of rows to return.

        Returns:
            A list of matching Song rows; empty if nothing matches.
        """
        return (
            db.query(Song)
            .options(defer(Song.fft_data))
            .filter(
                (Song.title.ilike(f"%{query}%")) | (Song.artist.ilike(f"%{query}%")) | (Song.album.ilike(f"%{query}%"))
            )
            .offset(skip)
            .limit(limit)
            .all()
        )

    @staticmethod
    def delete_song(db: Session, song_id: str) -> Song | None:
        """Delete a song row and the underlying file on disk.

        Missing files are ignored so the row can still be removed from the
        database.

        Returns:
            The deleted Song row if it existed, otherwise None.
        """
        song = db.query(Song).filter(Song.id == song_id).first()
        if song:
            if os.path.exists(song.file_path):
                os.remove(song.file_path)
            db.delete(song)
            db.commit()
        return song
