#!/usr/bin/env python3
"""
Automated Podcast Pipeline - WITH MISTRAL AI SUMMARY
=================================================
1. Transcribe podcasts
2. Generate summaries using Mistral AI (LeChatPro)
3. Email summaries (not full transcripts)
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
import time
import re
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# --- CONFIGURATION ---
# --- PODBEAN-HOSTED FINANCIAL PODCAST RSS FEEDS ---
RSS_FEEDS = {
    # Working
   "Goldman Sachs The Markets": "https://feeds.megaphone.fm/GLD9322922848",
   "At Any Rate Podcast": "https://feed.podbean.com/atanyrate/feed.xml",
   "NatWest Currency Exchange": "https://feeds.buzzsprout.com/2109661.rss", 
   "HSBC Global Viewpoint (PB)":  "https://feeds.acast.com/public/shows/hsbc-global-viewpoint-banking-and-markets",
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

# Mistral AI API configuration
MISTRAL_API_URL = "https://api.mistral.ai/v1/chat/completions"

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

def generate_mistral_summary(transcript, title):
    """Generate summary using Mistral AI API with fallback models"""
    try:
        print("🤖 Generating AI summary with Mistral AI...")
        
        # Get API key from environment
        mistral_api_key = os.getenv("MISTRAL_API_KEY")
        if not mistral_api_key:
            print("❌ MISTRAL_API_KEY not found in environment variables")
            print("💡 Add MISTRAL_API_KEY to your .env file")
            return None
        
        # Prepare the prompt
        system_prompt = """You are an expert financial analyst and podcast summarizer. 
Create a comprehensive, professional summary of this financial podcast transcript.

Your summary should include:
1. **Executive Summary** (2-3 sentences capturing the main theme)
2. **Key Financial Topics** (bullet points of main subjects discussed)
3. **Market Insights** (important observations, predictions, or analysis)
4. **Investment Implications** (actionable insights for investors)
5. **Notable Quotes** (1-2 impactful quotes if any)

Keep the summary concise but informative, around 300-500 words total."""

        user_prompt = f"""Please summarize this financial podcast transcript:

**Podcast Title:** {title}

**Transcript:**
{transcript[:8000]}"""  # Limit to avoid token limits

        headers = {
            "Authorization": f"Bearer {mistral_api_key}",
            "Content-Type": "application/json"
        }
        
        # Try different models in order of preference
        models_to_try = [
            "mistral-large-latest",
            "mistral-medium-latest", 
            "mistral-small-latest",
            "open-mistral-7b"
        ]
        
        for model_name in models_to_try:
            try:
                print(f"🔄 Trying {model_name}...")
                
                payload = {
                    "model": model_name,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ],
                    "temperature": 0.3,
                    "max_tokens": 1000
                }
                
                response = requests.post(MISTRAL_API_URL, headers=headers, json=payload, timeout=60)
                
                if response.status_code == 200:
                    result = response.json()
                    summary = result["choices"][0]["message"]["content"].strip()
                    print(f"✅ AI summary generated with {model_name} ({len(summary)} characters)")
                    return summary
                elif response.status_code == 429:
                    print(f"⚠️ Rate limit hit for {model_name}, trying next model...")
                    time.sleep(2)  # Brief pause before trying next model
                    continue
                else:
                    print(f"❌ API error {response.status_code} for {model_name}: {response.text}")
                    continue
                    
            except Exception as e:
                print(f"❌ Error with {model_name}: {e}")
                continue
        
        print("❌ All Mistral models failed or rate limited")
        return None
            
    except Exception as e:
        print(f"❌ Mistral AI error: {e}")
        return None

def generate_fallback_summary(transcript):
    """Generate a simple extractive summary as fallback"""
    try:
        print("🤖 Generating fallback extractive summary...")
        
        # Split into sentences
        sentences = re.split(r'[.!?]+', transcript)
        sentences = [s.strip() for s in sentences if len(s.strip()) > 20]
        
        if len(sentences) < 5:
            return transcript[:1000] + "..." if len(transcript) > 1000 else transcript
        
        # Take first, middle, and last sentences for basic coverage
        summary_sentences = []
        summary_sentences.append(sentences[0])  # Opening
        
        # Add some middle content
        mid_point = len(sentences) // 2
        for i in range(max(1, mid_point-2), min(len(sentences)-1, mid_point+3)):
            if len(' '.join(summary_sentences)) < 800:
                summary_sentences.append(sentences[i])
        
        # Add conclusion if space allows
        if len(' '.join(summary_sentences)) < 900 and len(sentences) > 1:
            summary_sentences.append(sentences[-1])
        
        summary = ' '.join(summary_sentences)
        print(f"✅ Fallback summary generated ({len(summary)} characters)")
        return summary
        
    except Exception as e:
        print(f"❌ Fallback summary error: {e}")
        return transcript[:1000] + "..." if len(transcript) > 1000 else transcript

def format_email_content(title, summary, transcript, episode_info):
    """Format the content for email"""
    formatted_content = f"""PODCAST SUMMARY
===============

Title: {title}
Published: {episode_info.get('published', 'Unknown')}
Processed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

{'='*60}
AI SUMMARY
{'='*60}

{summary}

{'='*60}
FULL TRANSCRIPT
{'='*60}

{transcript}

---
Generated automatically by Podcast Pipeline
Summary: AI-generated | Transcript: {len(transcript)} characters
"""
    return formatted_content

def send_email_summary(title, summary, transcript, date, episode_info):
    """Send email with AI summary and full transcript"""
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
            print("❌ Email credentials not configured in .env file")
            return False
        
        print("📧 Sending email...")
        print(f"📤 From: {email_from}")
        print(f"📥 To: {email_to}")
        
        # Create email
        msg = MIMEMultipart()
        msg['From'] = email_from
        msg['To'] = email_to
        msg['Subject'] = f"📊 Podcast Summary: {title}"
        
        # Format the content
        formatted_content = format_email_content(title, summary, transcript, episode_info)
        
        # Email body (summary first, then full transcript)
        body = f"""NEW PODCAST SUMMARY & TRANSCRIPT

🎙️ {title}
📅 {date}
📝 Summary: {len(summary)} characters
📄 Transcript: {len(transcript)} characters

{formatted_content}

---
Generated by Podcast Pipeline with Mistral AI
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
                    print("✅ Email sent successfully!")
                    print("📱 Check your inbox AND spam folder")
                    print(f"📧 Delivered to: {email_to}")
                    return True
                else:
                    print(f"⚠️ Some recipients refused: {refused}")
                    return False
                        
        except smtplib.SMTPAuthenticationError as e:
            print(f"❌ Gmail authentication failed!")
            print("💡 Check your EMAIL_PASSWORD in .env file (use App Password for Gmail)")
            return False
            
        except Exception as e:
            print(f"❌ SMTP error: {e}")
            return False
        
    except Exception as e:
        print(f"❌ Email setup failed: {e}")
        return False

def save_summary_file(title, summary, transcript, episode_info):
    """Save summary and transcript to file"""
    safe_title = "".join(c for c in title if c.isalnum() or c in (' ', '-', '_')).strip()[:50]
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    filename = f"{timestamp}_{safe_title}.txt"
    filepath = os.path.join(TRANSCRIPT_DIR, filename)
    
    formatted_content = format_email_content(title, summary, transcript, episode_info)
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(formatted_content)
    
    print(f"💾 Saved: {filename}")
    return filepath

def process_podcasts():
    """Main processing function - WITH MISTRAL AI SUMMARY"""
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
                if os.path.exists(audio_file):
                    os.remove(audio_file)
                continue
            
            # Generate AI summary
            summary = generate_mistral_summary(transcript, title)
            if not summary:
                print("⚠️ Mistral AI failed, using fallback summary...")
                summary = generate_fallback_summary(transcript)
            
            # Episode info
            episode_info = {
                'title': title,
                'published': published,
                'url': audio_url,
                'feed': feed_name
            }
            
            # Save summary file
            save_summary_file(title, summary, transcript, episode_info)
            
            # Send email with summary and transcript
            send_email_summary(title, summary, transcript, published, episode_info)
            
            # Mark as processed
            processed.append(episode_hash)
            save_processed(processed)
            
            # Clean up
            if os.path.exists(audio_file):
                os.remove(audio_file)
            
            print(f"🎉 Successfully processed: {title}")
            new_episodes += 1
            
        except Exception as e:
            print(f"❌ Error processing {feed_name}: {e}")
            import traceback
            traceback.print_exc()
    
    print(f"\n🎯 Pipeline complete: {new_episodes} new episodes processed")

if __name__ == "__main__":
    process_podcasts()