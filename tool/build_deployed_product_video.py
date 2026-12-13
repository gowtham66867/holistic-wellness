#!/usr/bin/env python3
"""Record the deployed Aayu UI and narrate only verified product behavior."""

import base64
import json
import os
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
WORK = Path('/tmp/aayu-deployed-video-work')
OUTPUT = ROOT / 'artifacts/pitch/Aayu-Product-Feature-Demo.mp4'
API = 'https://generativelanguage.googleapis.com/v1beta/interactions'
MODEL = 'gemini-3.8-flash-tts'
FONT = '/System/Library/Fonts/Supplemental/Arial.ttf'

SCENES = [
    {
        'id': 'arrival', 'source': 'live', 'caption': 'Aayu opens to Today',
        'voice': "This is the deployed Aayu wellness experience. It opens on Today, not a sign-in wall. Anyone can explore the public front end immediately. The familiar Google button is available for a verified personal account, but the page never assumes that knowing an email address is enough to enter somebody's private space. We are watching the live Cloud Run service, not a slide deck."
    },
    {
        'id': 'daily', 'source': 'live', 'caption': 'A private daily preview',
        'voice': "Here is the lightweight daily check-in. I can enter hours slept, minutes of movement, and my energy level, then see those signals together. The four areas beneath it offer a simple starting point for food, movement, focus, and sleep. In this public preview, these entries stay in the browser and are not sent to the server. Clearing them removes them from the page. It is deliberately useful without pretending to be a stored health record."
    },
    {
        'id': 'client', 'source': 'client', 'caption': 'Client workspace - synthetic local account',
        'voice': "With a verified account, the same application offers a deeper client workspace. This section is recorded with synthetic local test data, not a real person's health information. The client can keep check-ins, review history, build a starting plan, and choose exactly which fields a coach may see. The sharing controls separate sleep, movement, stress, energy, available time, and notes. Access is logged, and a client can review who accessed their data."
    },
    {
        'id': 'coach', 'source': 'coach', 'caption': 'Coach workspace - synthetic local account',
        'voice': "The coach side is a different role, again shown here with synthetic local data. A coach sees only assigned clients who have chosen to share. The team view, review queue, and group summary help organize follow-up. The server checks every access against assignment and current consent, and writes an audit event. Drafts stay under human review; nothing is automatically delivered to a client. This is a workflow for thoughtful coaching, not automated clinical care."
    },
    {
        'id': 'stripe', 'source': 'live', 'caption': 'Stripe test subscription - live configuration',
        'voice': "The paid layer is Aayu Plus at nine hundred and ninety nine rupees per month, in Stripe test mode only. The public catalog is live here. A guest cannot start checkout: the button remains disabled until a verified client account is present. On the server, checkout uses the account identity and an idempotency key. Paid access is granted only after payment is verified, with signed Stripe webhooks tracking renewals. The billing portal and cancellation flow are available to an account with a test subscription. No real money is taken in this demo."
    },
    {
        'id': 'close', 'source': 'live', 'caption': 'Live today - guarded by design',
        'voice': "This deployment also reports Sarvam voice as configured for eligible paid use. Gemini coaching generation is not configured on this particular Cloud Run service, so we do not present it as a live feature here. The important pattern is clear: an open, useful front door; verified access for personal records and payments; explicit sharing for coaches; and honest test billing. Explore the deployed Aayu demo and its public source on GitHub."
    },
]


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def secret(name):
    value = subprocess.check_output([
        'gcloud', 'secrets', 'versions', 'access', 'latest', f'--secret={name}',
        '--project=billing-dashboard-505116', '--account=gowtham@texmed.us',
    ])
    return value.decode().strip()


def duration(path):
    return float(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
        '-of', 'default=nw=1:nk=1', str(path),
    ]).strip())


def narration(key, index, words):
    target = WORK / f'voice-{index:02d}.wav'
    if target.exists() and target.stat().st_size > 1024:
        return target
    payload = {
        'model': MODEL,
        'input': [{'type': 'user_input', 'content': [{
            'type': 'text', 'text': words,
            'annotations': [{'type': 'speech_metadata', 'style': 'warm, precise, natural Indian English product-demo narration; measured pace, no hype'}],
        }]}],
        'response_format': {'type': 'audio'},
        'generation_config': {'speech_config': [{'voice': 'Kore'}]},
        'store': False,
    }
    request = urllib.request.Request(API, data=json.dumps(payload).encode(), headers={
        'Content-Type': 'application/json', 'x-goog-api-key': key,
    })
    try:
        with urllib.request.urlopen(request, timeout=240) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f'Gemini narration failed: HTTP {error.code}') from None
    audio = result.get('output_audio', {}).get('data')
    if not audio:
        audio = next((part.get('data') for step in result.get('steps', [])
                      if step.get('type') == 'model_output' for part in step.get('content', [])
                      if part.get('type') == 'audio'), None)
    if not audio:
        raise RuntimeError(f'Gemini returned no audio for {index}')
    target.write_bytes(base64.b64decode(audio))
    return target


def sarvam_narration(key, index, words):
    target = WORK / f'voice-{index:02d}.wav'
    if target.exists() and target.stat().st_size > 1024:
        return target
    request = urllib.request.Request('https://api.sarvam.ai/text-to-speech',
        data=json.dumps({'text': words, 'language_code': 'en-IN', 'model': 'bulbul:v4-flash',
                         'speaker': 'shubh_en_narration'}).encode(),
        headers={'Content-Type': 'application/json', 'api-subscription-key': key})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f'Sarvam narration failed: HTTP {error.code}') from None
    audios = result.get('audios') or []
    if not audios:
        raise RuntimeError(f'Sarvam returned no audio for {index}')
    target.write_bytes(base64.b64decode(audios[0]))
    return target


def encode(index, scene, voice):
    source = WORK / f'raw-{index:02d}.webm'
    target = WORK / f'clip-{index:02d}.mp4'
    pace = 1.07
    length = duration(voice) / pace + 0.75
    label = 'LIVE CLOUD RUN' if scene['source'] == 'live' else 'LOCAL SYNTHETIC TEST DATA'
    footer = WORK / f'footer-{index:02d}.png'
    image = Image.new('RGB', (1600, 55), '#12332e')
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1600, 3), fill='#0a8f78')
    title_font = ImageFont.truetype(FONT, 25)
    label_font = ImageFont.truetype(FONT, 18)
    draw.text((32, 13), scene['caption'], font=title_font, fill='white')
    draw.text((1568 - draw.textbbox((0, 0), label, font=label_font)[2], 18), label,
              font=label_font, fill='#b8dc71')
    image.save(footer)
    crop = 'crop=1200:675:0:0' if scene['source'] == 'live' else 'crop=1400:788:0:0'
    vf = (f'[0:v]fps=30,setpts=PTS/{pace},tpad=stop_mode=clone:stop_duration=2,{crop},scale=1600:900[screen];'
          '[screen][2:v]overlay=0:845:shortest=1,format=yuv420p[v]')
    run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(source), '-i', str(voice),
         '-loop', '1', '-i', str(footer), '-t', f'{length:.3f}',
         '-filter_complex', vf, '-map', '[v]', '-map', '1:a', '-af', f'atempo={pace},aresample=48000,apad=pad_dur=1',
         '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-r', '30',
         '-c:a', 'aac', '-b:a', '160k', '-ar', '48000', '-ac', '2', str(target)])
    return target


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    sarvam_key = None
    provider_file = WORK / 'narration-provider.txt'
    provider = provider_file.read_text().strip() if provider_file.exists() else MODEL
    gemini_key = secret('GEMINI_API_KEY') if provider == MODEL else None
    if provider != MODEL:
        sarvam_key = secret('aayu-sarvam-key')
    for index, scene in enumerate(SCENES):
        print(f'Narrating {scene["id"]} ({index + 1}/{len(SCENES)})', flush=True)
        try:
            voice = narration(gemini_key, index, scene['voice']) if provider == MODEL else sarvam_narration(sarvam_key, index, scene['voice'])
        except RuntimeError as error:
            if provider != MODEL or 'HTTP 402' not in str(error):
                raise
            provider = 'sarvam-bulbul-v4-flash'
            sarvam_key = secret('aayu-sarvam-key')
            provider_file.write_text(provider)
            print('Gemini TTS requires billing; switching to Sarvam.', flush=True)
            voice = sarvam_narration(sarvam_key, index, scene['voice'])
        scene['duration'] = duration(voice)
    (WORK / 'scenes.json').write_text(json.dumps(SCENES, indent=2))
    env = os.environ.copy()
    env['NODE_PATH'] = '/tmp/aayu-video/node_modules'
    if not all((WORK / f'raw-{index:02d}.webm').exists() for index in range(len(SCENES))):
        run(['node', str(ROOT / 'tool/capture_deployed_video.cjs'), str(WORK / 'scenes.json'), str(WORK)], env=env)
    clips = []
    for index, scene in enumerate(SCENES):
        print(f'Editing {scene["id"]}', flush=True)
        clips.append(encode(index, scene, WORK / f'voice-{index:02d}.wav'))
    playlist = WORK / 'clips.txt'
    playlist.write_text(''.join(f"file '{clip}'\n" for clip in clips))
    completed = WORK / 'finished.mp4'
    run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', str(playlist),
         '-c', 'copy', '-movflags', '+faststart', str(completed)])
    os.replace(completed, OUTPUT)
    print(json.dumps({'video': str(OUTPUT), 'duration_seconds': round(duration(OUTPUT), 1),
                      'size_mb': round(OUTPUT.stat().st_size / 1_000_000, 1), 'narration_model': provider}))


if __name__ == '__main__':
    main()
