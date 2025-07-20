#!/usr/bin/env python3
"""
Automated Podcast Pipeline - FULL TRANSCRIPT VERSION
==================================================
1. Transcribe podcasts
2. Email FULL transcripts (no summary)
3. Run automatically via GitHub Actions
"""
import feedparser
import requests
import os
import json
import smtplib
import whisper
from datetime import datetime
from pathlib import Path
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import hashlib
import time
import re

# --- CONFIGURATION ---
RSS_FEEDS = {
    "Goldman Sachs The Markets": "https://feeds.megaphone.fm/GLD9322922848",
    # Add more feeds here
}

# Directories
DOWNLOAD_DIR = "downloads"
TRANSCRIPT_DIR = "transcripts"
PROCESSED_FILE = "processed.json"

# Email config (from environment variables for security)
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587

# Whisper model to use (options: tiny, base, small, medium, large)
WHISPER_MODEL = "base"

def setup_directories():
    """Create necessary directories"""
    for dir_name in [DOWNLOAD_DIR, TRANSCRIPT_DIR]:
        Path(dir_name).mkdir(exist_ok=True)

def load_processed():
    """Load processed episodes"""
    if os.path.exists(PROCESSED_FILE):
        try:
            with open(PROCESSED_FILE, 'r') as f:
                return json.load(f)
        except:
            return []
    return []

def save_processed(processed_list):
    """Save processed episodes"""
    with open(PROCESSED_FILE, 'w') as f:
        json.dump(processed_list, f, indent=2)

def get_episode_hash(url):
    """Get unique hash for episode"""
    return hashlib.md5(url.encode()).hexdigest()[:12]

def download_podcast(url, filename):
    """Download podcast episode"""
    try:
        print(f"⬇️ Downloading...")
        headers = {'User-Agent': 'Mozilla/5.0 (compatible; PodcastBot/1.0)'}
        
        response = requests.get(url, headers=headers, stream=True, timeout=300)
        response.raise_for_status()
        
        with open(filename, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
        
        size = os.path.getsize(filename)
        print(f"✅ Downloaded {size // (1024*1024)} MB")
        return size > 100000
        
    except Exception as e:
        print(f"❌ Download failed: {e}")
        return False

def transcribe_audio(audio_file):
    """Transcribe using Whisper Python library"""
    try:
        print("🧠 Transcribing...")
        
        # Load Whisper model
        model = whisper.load_model(WHISPER_MODEL)
        
        # Transcribe
        result = model.transcribe(audio_file)
        transcript = result["text"].strip()
        
        if transcript:
            print(f"✅ Transcribed {len(transcript)} characters")
            return transcript
        else:
            print("❌ Empty transcript")
            return None
        
    except Exception as e:
        print(f"❌ Transcription error: {e}")
        return None

def format_transcript(transcript, title, episode_info):
    """Format the transcript for email"""
    formatted_transcript = f"""PODCAST TRANSCRIPT
==================

Title: {title}
Published: {episode_info.get('published', 'Unknown')}
Processed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

{'='*60}
FULL TRANSCRIPT
{'='*60}

{transcript}

---
Generated automatically by Podcast Pipeline
Character count: {len(transcript)}
"""
    return formatted_transcript

def send_email_transcript(title, transcript, date, episode_info):
    """Send email with full podcast transcript"""
    try:
        # Get email config from environment
        email_from = os.getenv("EMAIL_FROM")
        email_to = os.getenv("EMAIL_TO") 
        email_password = os.getenv("EMAIL_PASSWORD")
        
        # Debug: Check environment variables
        print(f"🔍 Debug - EMAIL_FROM: {'✅ Set' if email_from else '❌ Missing'}")
        print(f"🔍 Debug - EMAIL_TO: {'✅ Set' if email_to else '❌ Missing'}")
        print(f"🔍 Debug - EMAIL_PASSWORD: {'✅ Set' if email_password else '❌ Missing'}")
        
        if not all([email_from, email_to, email_password]):
            print("❌ Email credentials not configured")
            print("💡 Set these environment variables:")
            print("   export EMAIL_FROM='your-email@gmail.com'")
            print("   export EMAIL_TO='recipient@gmail.com'")
            print("   export EMAIL_PASSWORD='your-app-password'")
            return False
        
        print("📧 Sending email with full transcript...")
        print(f"📤 From: {email_from}")
        print(f"📥 To: {email_to}")
        print(f"📄 Transcript length: {len(transcript)} characters")
        
        # Create email
        msg = MIMEMultipart()
        msg['From'] = email_from
        msg['To'] = email_to
        msg['Subject'] = f"Podcast Transcript: {title}"
        
        # Format the full transcript
        formatted_transcript = format_transcript(transcript, title, episode_info)
        
        # Email body
        body = f"""NEW PODCAST TRANSCRIPT

Title: {title}
Date: {date}
Transcript Length: {len(transcript)} characters

{formatted_transcript}

---
Generated automatically by Podcast Pipeline
{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        
        msg.attach(MIMEText(body, 'plain'))
        
        # Send with improved error handling
        try:
            print(f"🔄 Connecting to Gmail SMTP...")
            
            with smtplib.SMTP("smtp.gmail.com", 587) as server:
                server.set_debuglevel(0)
                server.starttls()
                server.login(email_from, email_password)
                
                # Send and verify
                refused = server.send_message(msg)
                
                if not refused:
                    print("✅ Email with full transcript sent successfully!")
                    print("📱 Check your inbox AND spam folder")
                    print(f"📧 Delivered to: {email_to}")
                    return True
                else:
                    print(f"⚠️ Some recipients refused: {refused}")
                    return False
                        
        except smtplib.SMTPAuthenticationError as e:
            print(f"❌ Gmail authentication failed!")
            print("💡 If using Gmail, you need an 'App Password', not your regular password")
            print("   Go to: Google Account → Security → 2-Step Verification → App Passwords")
            return False
            
        except Exception as e:
            print(f"❌ SMTP error: {e}")
            return False
        
    except Exception as e:
        print(f"❌ Email setup failed: {e}")
        return False

def save_transcript_file(title, transcript, episode_info):
    """Save transcript to file (no summary)"""
    safe_title = "".join(c for c in title if c.isalnum() or c in (' ', '-', '_')).strip()[:50]
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    filename = f"{timestamp}_{safe_title}.txt"
    filepath = os.path.join(TRANSCRIPT_DIR, filename)
    
    formatted_transcript = format_transcript(transcript, title, episode_info)
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(formatted_transcript)
    
    print(f"💾 Saved transcript: {filename}")
    return filepath

def process_podcasts():
    """Main processing function - FULL TRANSCRIPT VERSION"""
    print("🚀 Starting automated podcast pipeline (FULL TRANSCRIPT MODE)...")
    setup_directories()
    
    processed = load_processed()
    new_episodes = 0
    
    for feed_name, feed_url in RSS_FEEDS.items():
        print(f"\n🔍 Checking: {feed_name}")
        
        try:
            # Parse RSS
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                print("❌ No episodes found")
                continue
            
            # Get latest episode
            latest = feed.entries[0]
            title = latest.title
            published = latest.get('published', 'Unknown')
            
            # Find audio URL
            audio_url = None
            if hasattr(latest, 'enclosures') and latest.enclosures:
                audio_url = latest.enclosures[0].url
            elif hasattr(latest, 'links'):
                for link in latest.links:
                    if 'audio' in link.get('type', ''):
                        audio_url = link.href
                        break
            
            if not audio_url:
                print("❌ No audio URL found")
                continue
            
            # Check if already processed
            episode_hash = get_episode_hash(audio_url)
            if episode_hash in processed:
                print(f"✅ Already processed: {title}")
                continue
            
            print(f"🎙️ New episode: {title}")
            
            # Download
            audio_file = os.path.join(DOWNLOAD_DIR, f"{episode_hash}.mp3")
            if not download_podcast(audio_url, audio_file):
                continue
            
            # Transcribe
            transcript = transcribe_audio(audio_file)
            if not transcript:
                if os.path.exists(audio_file):
                    os.remove(audio_file)
                continue
            
            # Episode info
            episode_info = {
                'title': title,
                'published': published,
                'url': audio_url,
                'feed': feed_name
            }
            
            # Save transcript file
            save_transcript_file(title, transcript, episode_info)
            
            # Send email with FULL transcript (no summary)
            send_email_transcript(title, transcript, published, episode_info)
            
            # Mark as processed
            processed.append(episode_hash)
            save_processed(processed)
            
            # Clean up
            if os.path.exists(audio_file):
                os.remove(audio_file)
            
            print(f"🎉 Successfully processed: {title}")
            print(f"📊 Transcript length: {len(transcript)} characters")
            new_episodes += 1
            
        except Exception as e:
            print(f"❌ Error processing {feed_name}: {e}")
            import traceback
            traceback.print_exc()
    
    print(f"\n🎯 Pipeline complete: {new_episodes} new episodes processed")
    print("📧 Full transcripts sent via email (no summaries)")

if __name__ == "__main__":
    process_podcasts()