#!/usr/bin/env python3
"""
Automated Podcast Pipeline - OPTIMIZED FOR AUTOMATION
====================================================
1. Transcribe podcasts
2. Generate summaries using Mistral AI
3. Email summaries automatically
4. Designed for GitHub Actions automation
"""
import feedparser
import requests
import os
import json
import smtplib
import whisper
from datetime import datetime, timedelta
from pathlib import Path
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import hashlib
import time
import re
import logging
from dotenv import load_dotenv

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

# --- CONFIGURATION ---
RSS_FEEDS = {
    "Goldman Sachs The Markets": "https://feeds.megaphone.fm/GLD9322922848",
    "At Any Rate Podcast": "https://feed.podbean.com/atanyrate/feed.xml",
    "NatWest Currency Exchange": "https://feeds.buzzsprout.com/2109661.rss", 
    "HSBC Global Viewpoint": "https://feeds.acast.com/public/shows/hsbc-global-viewpoint-banking-and-markets",
    "Thoughts on the Market": "https://rss.art19.com/thoughts-on-the-market",
    "Global Data Pod": "https://feed.podbean.com/globaldatapod/feed.xml",
    "Goldman Sachs Exchanges": "https://feeds.megaphone.fm/GLD9218176758",
    "UBS On-Air Market Moves": "https://secure.ubs.com/us/en/wealth-management/misc/researchpodcast/_jcr_content/mainpar/toplevelgrid/col1/responsivepodcast_28.itunes.xml",
    
    # Other podcasts discovered
 #  "UBS On-Air Market Moves (Alt)": "https://www.ubs.com/us/en/wealth-management/insights/podcasts/_jcr_content/root/contentarea/mainpar/toplevelgrid_1112494256/col_1/tabteaser/tabteasersplit/innergrid/col_1/responsivepodcast_co.rss20.xml?campID=RSS",
 #   "UBS On-Air In the Now": "https://www.ubs.com/us/en/wealth-management/insights/podcasts/_jcr_content/root/contentarea/mainpar/toplevelgrid_1112494256/col_1/tabteaser/tabteasersplit_1791896752/innergrid_208717120/col_1/responsivepodcast_co.rss20.xml?campID=RSS",
 #  "UBS On-Air Conversations": "https://www.ubs.com/us/en/wealth-management/insights/podcasts/_jcr_content/root/contentarea/mainpar/toplevelgrid_1112494256/col_1/tabteaser/tabteasersplit_667840904/innergrid_573832891/col_1/responsivepodcast.rss20.xml?campID=RSS",
 #   "CNBC - The Exchange": "https://feeds.simplecast.com/tc4zxWgX",
 #   "BlackRock - The Bid": "https://rss.art19.com/the-bid",
 #  "Invest Like the Best": "https://feeds.libsyn.com/85372/rss",
}

# Directories
DOWNLOAD_DIR = "downloads"
TRANSCRIPT_DIR = "transcripts"
PROCESSED_FILE = "processed.json"

# Configuration
WHISPER_MODEL = "base"
MISTRAL_API_URL = "https://api.mistral.ai/v1/chat/completions"
MAX_RETRIES = 3
RETRY_DELAY = 5

class PodcastProcessor:
    def __init__(self):
        self.setup_directories()
        self.processed = self.load_processed()
        self.new_episodes = 0

    def setup_directories(self):
        """Create necessary directories"""
        for dir_name in [DOWNLOAD_DIR, TRANSCRIPT_DIR]:
            Path(dir_name).mkdir(exist_ok=True)

    def load_processed(self):
        """Load processed episodes with error handling"""
        try:
            if os.path.exists(PROCESSED_FILE):
                with open(PROCESSED_FILE, 'r') as f:
                    data = json.load(f)
                    # Clean old entries (older than 30 days)
                    if isinstance(data, list):
                        return data
                    elif isinstance(data, dict):
                        cutoff_date = datetime.now() - timedelta(days=30)
                        return [k for k, v in data.items() 
                               if datetime.fromisoformat(v.get('processed', '1900-01-01')) > cutoff_date]
            return []
        except Exception as e:
            logger.error(f"Error loading processed file: {e}")
            return []

    def save_processed(self):
        """Save processed episodes with timestamp"""
        try:
            processed_data = {}
            for episode_hash in self.processed:
                processed_data[episode_hash] = {
                    'processed': datetime.now().isoformat(),
                    'version': '2.0'
                }
            
            with open(PROCESSED_FILE, 'w') as f:
                json.dump(processed_data, f, indent=2)
            logger.info(f"Saved {len(self.processed)} processed episodes")
        except Exception as e:
            logger.error(f"Error saving processed file: {e}")

    def get_episode_hash(self, url, title=""):
        """Get unique hash for episode"""
        unique_string = f"{url}_{title}".encode()
        return hashlib.md5(unique_string).hexdigest()[:12]

    def is_recent_episode(self, published_date, max_days=7):
        """Check if episode is recent (within max_days)"""
        try:
            if not published_date or published_date == 'Unknown':
                return True  # Process if we can't determine age
            
            # Parse various date formats
            import dateutil.parser
            episode_date = dateutil.parser.parse(published_date)
            cutoff_date = datetime.now(episode_date.tzinfo) - timedelta(days=max_days)
            
            return episode_date > cutoff_date
        except Exception:
            return True  # Default to processing if date parsing fails

    def download_with_retry(self, url, filename, max_retries=MAX_RETRIES):
        """Download with retry logic"""
        for attempt in range(max_retries):
            try:
                logger.info(f"Downloading attempt {attempt + 1}/{max_retries}")
                
                headers = {
                    'User-Agent': 'Mozilla/5.0 (compatible; PodcastBot/1.0)',
                    'Accept': 'audio/*,*/*;q=0.9',
                    'Accept-Encoding': 'gzip, deflate'
                }
                
                response = requests.get(url, headers=headers, stream=True, timeout=300)
                response.raise_for_status()
                
                total_size = int(response.headers.get('content-length', 0))
                logger.info(f"File size: {total_size // (1024*1024)} MB")
                
                with open(filename, 'wb') as f:
                    downloaded = 0
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                            downloaded += len(chunk)
                
                size = os.path.getsize(filename)
                if size > 100000:  # At least 100KB
                    logger.info(f"✅ Downloaded {size // (1024*1024)} MB")
                    return True
                else:
                    logger.warning(f"File too small: {size} bytes")
                    
            except Exception as e:
                logger.error(f"Download attempt {attempt + 1} failed: {e}")
                if attempt < max_retries - 1:
                    time.sleep(RETRY_DELAY)
                
        return False

    def transcribe_with_fallback(self, audio_file):
        """Transcribe with model fallback"""
        models = ["base", "tiny", "small"]
        
        for model_name in models:
            try:
                logger.info(f"Transcribing with {model_name} model...")
                model = whisper.load_model(model_name)
                result = model.transcribe(audio_file)
                transcript = result["text"].strip()
                
                if len(transcript) > 50:  # Minimum viable transcript
                    logger.info(f"✅ Transcribed {len(transcript)} characters")
                    return transcript
                else:
                    logger.warning(f"Transcript too short with {model_name}")
                    
            except Exception as e:
                logger.error(f"Transcription failed with {model_name}: {e}")
                continue
        
        return None

    def generate_mistral_summary(self, transcript, title):
        """Enhanced Mistral AI summary generation"""
        try:
            mistral_api_key = os.getenv("MISTRAL_API_KEY")
            if not mistral_api_key:
                logger.error("MISTRAL_API_KEY not found")
                return None
            
            # Enhanced prompt for better financial summaries
            system_prompt = """You are a senior financial analyst and podcast expert. 
Create a professional, actionable summary of this financial podcast.

Structure your response as:
1. **Executive Summary** (2-3 sentences)
2. **Key Financial Topics** (4-6 bullet points)
3. **Market Analysis** (key insights, predictions, data points)
4. **Investment Takeaways** (actionable insights)
5. **Notable Quotes** (1-2 impactful quotes if present)

Focus on concrete information, numbers, and actionable insights.
Keep it concise but comprehensive (400-600 words)."""

            # Optimize transcript for API limits
            transcript_excerpt = transcript[:10000] if len(transcript) > 10000 else transcript
            
            user_prompt = f"""Podcast: {title}

Transcript:
{transcript_excerpt}"""

            headers = {
                "Authorization": f"Bearer {mistral_api_key}",
                "Content-Type": "application/json"
            }
            
            # Try models in order of preference
            models = ["mistral-large-latest", "mistral-medium-latest", "mistral-small-latest"]
            
            for model_name in models:
                try:
                    payload = {
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        "temperature": 0.2,
                        "max_tokens": 1200
                    }
                    
                    response = requests.post(MISTRAL_API_URL, headers=headers, json=payload, timeout=60)
                    
                    if response.status_code == 200:
                        result = response.json()
                        summary = result["choices"][0]["message"]["content"].strip()
                        logger.info(f"✅ AI summary generated with {model_name}")
                        return summary
                    elif response.status_code == 429:
                        logger.warning(f"Rate limit for {model_name}, trying next...")
                        time.sleep(5)
                        continue
                    else:
                        logger.error(f"API error {response.status_code} for {model_name}")
                        continue
                        
                except Exception as e:
                    logger.error(f"Error with {model_name}: {e}")
                    continue
            
            return None
            
        except Exception as e:
            logger.error(f"Mistral AI error: {e}")
            return None

    def generate_fallback_summary(self, transcript):
        """Enhanced fallback summary"""
        try:
            # Extract key sentences using simple heuristics
            sentences = re.split(r'[.!?]+', transcript)
            sentences = [s.strip() for s in sentences if len(s.strip()) > 30]
            
            if len(sentences) < 3:
                return transcript[:800] + "..." if len(transcript) > 800 else transcript
            
            # Score sentences based on financial keywords
            financial_keywords = [
                'market', 'investment', 'economy', 'financial', 'rate', 'inflation',
                'stock', 'bond', 'currency', 'bank', 'profit', 'revenue', 'growth',
                'analysis', 'forecast', 'outlook', 'strategy', 'risk', 'return'
            ]
            
            scored_sentences = []
            for sentence in sentences:
                score = sum(1 for keyword in financial_keywords 
                           if keyword.lower() in sentence.lower())
                scored_sentences.append((score, sentence))
            
            # Sort by score and take top sentences
            scored_sentences.sort(key=lambda x: x[0], reverse=True)
            top_sentences = [s[1] for s in scored_sentences[:5]]
            
            # Add structure
            summary = f"Key Points from this Financial Podcast:\n\n"
            summary += "\n\n".join(f"• {sentence}" for sentence in top_sentences)
            
            return summary
            
        except Exception as e:
            logger.error(f"Fallback summary error: {e}")
            return transcript[:800] + "..." if len(transcript) > 800 else transcript

    def send_email_with_retry(self, title, summary, transcript, date, episode_info):
        """Send email with retry logic"""
        for attempt in range(MAX_RETRIES):
            try:
                if self.send_email_summary(title, summary, transcript, date, episode_info):
                    return True
                else:
                    logger.warning(f"Email attempt {attempt + 1} failed")
                    if attempt < MAX_RETRIES - 1:
                        time.sleep(RETRY_DELAY)
            except Exception as e:
                logger.error(f"Email attempt {attempt + 1} error: {e}")
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_DELAY)
        
        return False

    def send_email_summary(self, title, summary, transcript, date, episode_info):
        """Send email with enhanced formatting"""
        try:
            email_from = os.getenv("EMAIL_FROM")
            email_to = os.getenv("EMAIL_TO")
            email_password = os.getenv("EMAIL_PASSWORD")
            
            if not all([email_from, email_to, email_password]):
                logger.error("Email credentials not configured")
                return False
            
            msg = MIMEMultipart()
            msg['From'] = email_from
            msg['To'] = email_to
            msg['Subject'] = f"{episode_info.get('feed', 'Unknown')}: {title}"
            
            # Enhanced email body
            body = f"""🎙️ NEW FINANCIAL PODCAST PROCESSED

📌 Title: {title}
🏢 Source: {episode_info.get('feed', 'Unknown')}
📅 Published: {date}
🕐 Processed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

{'='*60}
🤖 AI SUMMARY
{'='*60}

{summary}

{'='*60}
📝 FULL TRANSCRIPT ({len(transcript)} characters)
{'='*60}

{transcript}

---
🔄 Automated by Podcast Pipeline
🤖 AI Summary: Mistral AI
🎯 Transcript: OpenAI Whisper
⏰ Next check: {(datetime.now() + timedelta(hours=2)).strftime('%H:%M')}
"""
            
            msg.attach(MIMEText(body, 'plain'))
            
            with smtplib.SMTP("smtp.gmail.com", 587) as server:
                server.starttls()
                server.login(email_from, email_password)
                server.send_message(msg)
                
            logger.info(f"✅ Email sent successfully to {email_to}")
            return True
            
        except Exception as e:
            logger.error(f"Email error: {e}")
            return False

    def process_feed(self, feed_name, feed_url):
        """Process a single RSS feed"""
        try:
            logger.info(f"🔍 Checking: {feed_name}")
            
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                logger.warning(f"No episodes found for {feed_name}")
                return False
            
            # Process up to 2 recent episodes
            processed_count = 0
            for entry in feed.entries[:2]:  # Check latest 2 episodes
                title = entry.title
                published = entry.get('published', 'Unknown')
                
                # Skip if not recent
                if not self.is_recent_episode(published):
                    logger.info(f"Skipping old episode: {title}")
                    continue
                
                # Find audio URL
                audio_url = None
                if hasattr(entry, 'enclosures') and entry.enclosures:
                    for enclosure in entry.enclosures:
                        if 'audio' in enclosure.get('type', ''):
                            audio_url = enclosure.url
                            break
                
                if not audio_url and hasattr(entry, 'links'):
                    for link in entry.links:
                        if 'audio' in link.get('type', ''):
                            audio_url = link.href
                            break
                
                if not audio_url:
                    logger.warning(f"No audio URL found for: {title}")
                    continue
                
                # Check if already processed
                episode_hash = self.get_episode_hash(audio_url, title)
                if episode_hash in self.processed:
                    logger.info(f"✅ Already processed: {title}")
                    continue
                
                # Process the episode
                if self.process_episode(entry, audio_url, feed_name):
                    self.processed.append(episode_hash)
                    processed_count += 1
                    self.new_episodes += 1
                    
                    # Save progress after each episode
                    self.save_processed()
                    
                    # Rate limiting
                    time.sleep(2)
                
            return processed_count > 0
            
        except Exception as e:
            logger.error(f"Error processing feed {feed_name}: {e}")
            return False

    def process_episode(self, entry, audio_url, feed_name):
        """Process a single episode"""
        title = entry.title
        published = entry.get('published', 'Unknown')
        
        logger.info(f"🎙️ Processing: {title}")
        
        # Download
        episode_hash = self.get_episode_hash(audio_url, title)
        audio_file = os.path.join(DOWNLOAD_DIR, f"{episode_hash}.mp3")
        
        try:
            if not self.download_with_retry(audio_url, audio_file):
                logger.error(f"Failed to download: {title}")
                return False
            
            # Transcribe
            transcript = self.transcribe_with_fallback(audio_file)
            if not transcript:
                logger.error(f"Failed to transcribe: {title}")
                return False
            
            # Generate summary
            summary = self.generate_mistral_summary(transcript, title)
            if not summary:
                logger.warning("Using fallback summary...")
                summary = self.generate_fallback_summary(transcript)
            
            # Episode info
            episode_info = {
                'title': title,
                'published': published,
                'url': audio_url,
                'feed': feed_name,
                'hash': episode_hash
            }
            
            # Save to file
            self.save_summary_file(title, summary, transcript, episode_info)
            
            # Send email
            if self.send_email_with_retry(title, summary, transcript, published, episode_info):
                logger.info(f"🎉 Successfully processed: {title}")
                return True
            else:
                logger.error(f"Failed to send email for: {title}")
                return False
                
        except Exception as e:
            logger.error(f"Error processing episode {title}: {e}")
            return False
        finally:
            # Clean up
            if os.path.exists(audio_file):
                os.remove(audio_file)

    def save_summary_file(self, title, summary, transcript, episode_info):
        """Save summary to file with metadata"""
        safe_title = "".join(c for c in title if c.isalnum() or c in (' ', '-', '_')).strip()[:50]
        timestamp = datetime.now().strftime("%Y%m%d_%H%M")
        filename = f"{timestamp}_{safe_title}.txt"
        filepath = os.path.join(TRANSCRIPT_DIR, filename)
        
        content = f"""PODCAST SUMMARY & TRANSCRIPT
{'='*50}

📌 Title: {title}
🏢 Source: {episode_info.get('feed', 'Unknown')}
📅 Published: {episode_info.get('published', 'Unknown')}
🕐 Processed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
🔗 Audio URL: {episode_info.get('url', 'Unknown')}
🆔 Hash: {episode_info.get('hash', 'Unknown')}

{'='*50}
🤖 AI SUMMARY
{'='*50}

{summary}

{'='*50}
📝 FULL TRANSCRIPT ({len(transcript)} characters)
{'='*50}

{transcript}

---
Generated by Automated Podcast Pipeline
"""
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        
        logger.info(f"💾 Saved: {filename}")

    def run(self):
        """Main execution method"""
        logger.info("🚀 Starting automated podcast pipeline...")
        
        start_time = datetime.now()
        
        for feed_name, feed_url in RSS_FEEDS.items():
            try:
                self.process_feed(feed_name, feed_url)
                # Rate limiting between feeds
                time.sleep(5)
            except Exception as e:
                logger.error(f"Error with feed {feed_name}: {e}")
                continue
        
        # Final save
        self.save_processed()
        
        duration = datetime.now() - start_time
        logger.info(f"🎯 Pipeline complete: {self.new_episodes} new episodes in {duration}")
        
        return self.new_episodes

def main():
    """Main function for automation"""
    processor = PodcastProcessor()
    return processor.run()

if __name__ == "__main__":
    main()