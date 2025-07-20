#!/usr/bin/env python3
"""
Automated Podcast Pipeline
==========================
1. Transcribe podcasts
2. Generate AI summaries  
3. Email summaries
4. Run automatically via GitHub Actions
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

def summarize_with_openai(transcript, title):
    """Generate summary using OpenAI API"""
    import time
    
    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            print("❌ OpenAI API key not found")
            return None
        
        print("🤖 Generating AI summary...")
        
        # Truncate if too long
        max_chars = 12000
        if len(transcript) > max_chars:
            transcript = transcript[:max_chars] + "\n\n[Transcript truncated...]"
        
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        
        data = {
            "model": "gpt-4o-mini",
            "messages": [
                {
                    "role": "system",
                    "content": "You are a financial analyst. Create concise, actionable summaries of financial podcasts. Focus on key insights, market views, and actionable information."
                },
                {
                    "role": "user", 
                    "content": f"""Please summarize this financial podcast episode titled "{title}".

Structure your response as follows:

🎯 MAIN TOPICS
• List 2-3 key themes

💡 KEY INSIGHTS  
• List 3-4 important takeaways

📈 MARKET VIEWS
• Any specific predictions or analysis

⚡ ACTION ITEMS
• Recommendations or things to watch

Keep it concise and actionable.

TRANSCRIPT:
{transcript}"""
                }
            ],
            "temperature": 0.3,
            "max_tokens": 800
        }
        
        response = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers=headers,
            json=data,
            timeout=60
        )
        
        if response.status_code == 200:
            result = response.json()
            summary = result['choices'][0]['message']['content']
            print("✅ Summary generated")
            return summary
        else:
            print(f"❌ OpenAI API error: {response.status_code}")
            return None
            
    except Exception as e:
        print(f"❌ Summary generation failed: {e}")
        return None

def send_email_summary(title, summary, date):
    """Send email with podcast summary"""
    try:
        # Get email config from environment
        email_from = os.getenv("EMAIL_FROM")
        email_to = os.getenv("EMAIL_TO") 
        email_password = os.getenv("EMAIL_PASSWORD")
        
        if not all([email_from, email_to, email_password]):
            print("❌ Email credentials not configured")
            return False
        
        print("📧 Sending email...")
        
        # Create email
        msg = MIMEMultipart()
        msg['From'] = email_from
        msg['To'] = email_to
        msg['Subject'] = f"🎧 Podcast Summary: {title}"
        
        # Email body
        body = f"""📻 NEW PODCAST SUMMARY

🎙️ {title}
📅 {date}

{summary if summary else "⚠️ Summary generation failed - please check the transcript manually."}

---
🤖 Generated automatically by Podcast Pipeline
⏰ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        
        msg.attach(MIMEText(body, 'plain'))
        
        # Send email
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.starttls()
            server.login(email_from, email_password)
            server.send_message(msg)
        
        print("✅ Email sent successfully!")
        return True
        
    except Exception as e:
        print(f"❌ Email failed: {e}")
        return False

def save_transcript_with_summary(title, transcript, summary, episode_info):
    """Save transcript and summary to file"""
    safe_title = "".join(c for c in title if c.isalnum() or c in (' ', '-', '_')).strip()[:50]
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    filename = f"{timestamp}_{safe_title}.txt"
    filepath = os.path.join(TRANSCRIPT_DIR, filename)
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(f"PODCAST SUMMARY & TRANSCRIPT\n")
        f.write(f"============================\n\n")
        f.write(f"Title: {title}\n")
        f.write(f"Published: {episode_info.get('published', 'Unknown')}\n")
        f.write(f"Processed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"\n{'='*50}\n")
        f.write(f"AI SUMMARY\n")
        f.write(f"{'='*50}\n\n")
        
        if summary:
            f.write(summary)
        else:
            f.write("❌ Summary generation failed")
        
        f.write(f"\n\n{'='*50}\n")
        f.write(f"FULL TRANSCRIPT\n") 
        f.write(f"{'='*50}\n\n")
        f.write(transcript)
    
    print(f"💾 Saved: {filename}")
    return filepath

def process_podcasts():
    """Main processing function"""
    print("🚀 Starting automated podcast pipeline...")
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
                os.remove(audio_file)
                continue
            
            # Generate summary
            summary = summarize_with_openai(transcript, title)
            
            # Save transcript + summary
            episode_info = {
                'title': title,
                'published': published,
                'url': audio_url,
                'feed': feed_name
            }
            
            save_transcript_with_summary(title, transcript, summary, episode_info)
            
            # Send email
            send_email_summary(title, summary, published)
            
            # Mark as processed
            processed.append(episode_hash)
            save_processed(processed)
            
            # Clean up
            os.remove(audio_file)
            
            print(f"🎉 Successfully processed: {title}")
            new_episodes += 1
            
        except Exception as e:
            print(f"❌ Error processing {feed_name}: {e}")
    
    print(f"\n🎯 Pipeline complete: {new_episodes} new episodes processed")

if __name__ == "__main__":
    process_podcasts()