# Example renders

The example ships no video files, so `validate` reports every render as missing. To try `validate` with real files, generate silent test clips with FFmpeg:

```bash
for id in tide-1-en-ig tide-1-fr-ig tide-2-en-ig tide-3-fr-ig tide-4-en-ig tide-5-fr-ig tide-6-en-ig story-w51-ig tide-7-en-yt; do
  ffmpeg -v error -f lavfi -i "color=c=navy:s=1080x1920:d=20" -c:v libx264 -pix_fmt yuv420p "$id.mp4"
done
```

Each clip is a plain colour, so every one gets a different hash only if you change the colour per clip. The duplicate check will otherwise flag them, which is a good way to see it working.
