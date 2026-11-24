from api.deps import audio_mime_type


def test_upload_and_playback_share_one_type_per_extension():
    assert audio_mime_type("gs://bucket/clip.aac", "audio/mpeg") == "audio/aac"
    assert audio_mime_type("gs://bucket/clip.OPUS", "audio/mpeg") == "audio/opus"
    assert audio_mime_type("gs://bucket/clip", "audio/webm") == "audio/webm"
