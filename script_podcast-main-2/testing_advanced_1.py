#!/usr/bin/env python3
"""
Optimized Automated Podcast Pipeline
==================================
Transcribe podcasts, generate AI summaries, and email results
"""
import feedparser
import requests
import os
import json
import smtplib
import whisper
import hashlib
import time
import re
import logging
from datetime import datetime, timedelta
from pathlib import Path
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
import dateutil.parser

# Setup
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)
load_dotenv()

# Configuration
RSS_FEEDS = {
    "Luke Gromen - Global Finance Explained": "https://feeds.simplecast.com/MLdpYXYI",
}

DIRS = {"downloads": "downloads", "transcripts": "transcripts"}
PROCESSED_FILE = "processed.json"
WHISPER_MODEL = "base"
MISTRAL_API_URL = "https://api.mistral.ai/v1/chat/completions"
MAX_RETRIES = 3

class PodcastProcessor:
    def __init__(self):
        for dir_path in DIRS.values():
            Path(dir_path).mkdir(exist_ok=True)
        self.processed = self.load_processed()
        self.new_episodes = 0

    def load_processed(self):
        """Load processed episodes"""
        try:
            if os.path.exists(PROCESSED_FILE):
                with open(PROCESSED_FILE, 'r') as f:
                    data = json.load(f)
                    return data if isinstance(data, list) else list(data.keys())
            return []
        except Exception as e:
            logger.error(f"Error loading processed file: {e}")
            return []

    def save_processed(self):
        """Save processed episodes"""
        try:
            with open(PROCESSED_FILE, 'w') as f:
                json.dump(self.processed, f, indent=2)
        except Exception as e:
            logger.error(f"Error saving processed file: {e}")

    def get_episode_hash(self, url, title=""):
        """Generate unique hash for episode"""
        return hashlib.md5(f"{url}_{title}".encode()).hexdigest()[:12]

    def is_recent_episode(self, published_date, max_days=7):
        """Check if episode is recent"""
        try:
            if not published_date or published_date == 'Unknown':
                return True
            episode_date = dateutil.parser.parse(published_date)
            cutoff_date = datetime.now(episode_date.tzinfo) - timedelta(days=max_days)
            return episode_date > cutoff_date
        except:
            return True

    def download_audio(self, url, filename):
        """Download audio file with retry"""
        headers = {
            'User-Agent': 'Mozilla/5.0 (compatible; PodcastBot/1.0)',
            'Accept': 'audio/*,*/*;q=0.9'
        }
        
        for attempt in range(MAX_RETRIES):
            try:
                response = requests.get(url, headers=headers, stream=True, timeout=300)
                response.raise_for_status()
                
                with open(filename, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                
                if os.path.getsize(filename) > 100000:  # At least 100KB
                    logger.info(f"✅ Downloaded {os.path.getsize(filename) // (1024*1024)} MB")
                    return True
                    
            except Exception as e:
                logger.error(f"Download attempt {attempt + 1} failed: {e}")
                if attempt < MAX_RETRIES - 1:
                    time.sleep(5)
        
        return False

    def transcribe_audio(self, audio_file):
        """Transcribe audio to text"""
        models = ["base", "tiny", "small"]
        
        for model_name in models:
            try:
                logger.info(f"Transcribing with {model_name} model...")
                model = whisper.load_model(model_name)
                result = model.transcribe(audio_file)
                transcript = result["text"].strip()
                
                if len(transcript) > 50:
                    logger.info(f"✅ Transcribed {len(transcript)} characters")
                    return transcript
                    
            except Exception as e:
                logger.error(f"Transcription failed with {model_name}: {e}")
        
        return None

    def generate_ai_summary(self, transcript, title):
        """Generate AI summary using Mistral with original format"""
        try:
            api_key = os.getenv("MISTRAL_API_KEY")
            if not api_key:
                return self.generate_fallback_summary(transcript)
            
            # Truncate transcript if too long
            max_length = 8000
            transcript_excerpt = transcript[:max_length]
            if len(transcript) > max_length:
                transcript_excerpt += "..."
            
            system_prompt = """You are a financial podcast analyst. Create a professional summary with this EXACT format:

**Executive Summary**
[2-3 sentences describing the main topics and key takeaways]

**Key Financial Topics**
* **Topic 1**: [Brief description]
* **Topic 2**: [Brief description]
* **Topic 3**: [Brief description]
[Continue with more topics as needed]

Keep the format consistent and professional. Focus on actionable financial insights."""

            user_prompt = f"""Please analyze this financial podcast transcript and provide a summary following the exact format specified.

Title: {title}

Transcript:
{transcript_excerpt}"""

            payload = {
                "model": "mistral-large-latest",
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                "temperature": 0.2,
                "max_tokens": 1200
            }
            
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            }
            
            response = requests.post(MISTRAL_API_URL, headers=headers, json=payload, timeout=60)
            
            if response.status_code == 200:
                result = response.json()
                summary = result["choices"][0]["message"]["content"].strip()
                logger.info("✅ AI summary generated")
                return summary
                
        except Exception as e:
            logger.error(f"AI summary error: {e}")
        
        return self.generate_fallback_summary(transcript)

    def generate_fallback_summary(self, transcript):
        """Generate basic summary from transcript"""
        try:
            sentences = [s.strip() for s in re.split(r'[.!?]+', transcript) if len(s.strip()) > 30]
            
            if len(sentences) < 3:
                return transcript[:800] + "..." if len(transcript) > 800 else transcript
            
            # Score sentences by financial keywords
            keywords = ['market', 'investment', 'economy', 'financial', 'rate', 'inflation', 
                       'stock', 'bond', 'currency', 'bank', 'profit', 'revenue', 'growth']
            
            scored = [(sum(1 for kw in keywords if kw.lower() in s.lower()), s) for s in sentences]
            scored.sort(key=lambda x: x[0], reverse=True)
            
            top_sentences = [s[1] for s in scored[:5]]
            
            # Format as Executive Summary + Key Topics
            fallback_summary = "**Executive Summary**\n"
            fallback_summary += f"This financial podcast covers {len(top_sentences)} key discussion points including market analysis and investment insights.\n\n"
            fallback_summary += "**Key Financial Topics**\n"
            for i, sentence in enumerate(top_sentences, 1):
                fallback_summary += f"* **Topic {i}**: {sentence}\n"
            
            return fallback_summary
            
        except Exception as e:
            logger.error(f"Fallback summary error: {e}")
            return transcript[:800] + "..." if len(transcript) > 800 else transcript

    def send_email(self, title, summary, transcript, date, feed_name):
        """Send email summary with original format"""
        try:
            email_from = os.getenv("EMAIL_FROM")
            email_to = os.getenv("EMAIL_TO")
            email_password = os.getenv("EMAIL_PASSWORD")
            
            if not all([email_from, email_to, email_password]):
                logger.error("Email credentials not configured")
                return False
            
            msg = MIMEMultipart('alternative')
            msg['From'] = email_from
            msg['To'] = email_to
            msg['Subject'] = f"🎙️ {feed_name}: {title}"
            
            # Create the original format intro section
            intro_section = f"""🎙️ NEW FINANCIAL PODCAST PROCESSED
📌 Title: {title}
🏢 Source: {feed_name}
📅 Published: {date}
🕐 Processed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
============================================================
🤖 AI SUMMARY
============================================================"""
            
            # Create HTML email body with original format preserved
            html_body = f"""
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="UTF-8">
                <style>
                    body {{
                        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                        line-height: 1.6;
                        color: #333;
                        max-width: 800px;
                        margin: 0 auto;
                        background-color: #f8f9fa;
                        padding: 20px;
                    }}
                    .container {{
                        background-color: white;
                        border-radius: 8px;
                        padding: 30px;
                        box-shadow: 0 2px 10px rgba(0,0,0,0.1);
                    }}
                    .original-format {{
                        background-color: #f8f9fa;
                        border: 1px solid #e9ecef;
                        border-radius: 4px;
                        padding: 20px;
                        font-family: 'Courier New', monospace;
                        font-size: 14px;
                        line-height: 1.4;
                        color: #495057;
                        margin-bottom: 30px;
                        white-space: pre-line;
                    }}
                    .summary-content {{
                        background-color: #f7fafc;
                        padding: 20px;
                        border-radius: 8px;
                        border-left: 4px solid #667eea;
                        margin-bottom: 30px;
                    }}
                    .summary-content h3 {{
                        color: #2d3748;
                        margin-top: 25px;
                        margin-bottom: 10px;
                        font-size: 18px;
                    }}
                    .summary-content h3:first-child {{
                        margin-top: 0;
                    }}
                    .summary-content ul {{
                        margin: 10px 0;
                        padding-left: 20px;
                    }}
                    .summary-content li {{
                        margin: 8px 0;
                        line-height: 1.5;
                    }}
                    .section-title {{
                        font-size: 20px;
                        font-weight: 700;
                        color: #2d3748;
                        margin-bottom: 15px;
                        padding-bottom: 8px;
                        border-bottom: 2px solid #e2e8f0;
                        display: flex;
                        align-items: center;
                        gap: 10px;
                    }}
                    .transcript-section {{
                        background-color: #fafafa;
                        padding: 20px;
                        border-radius: 8px;
                        border: 1px solid #e2e8f0;
                    }}
                    .transcript-content {{
                        max-height: 300px;
                        overflow-y: auto;
                        line-height: 1.6;
                        font-family: Georgia, serif;
                        color: #4a5568;
                    }}
                    .footer {{
                        text-align: center;
                        margin-top: 30px;
                        padding-top: 20px;
                        border-top: 1px solid #e2e8f0;
                        color: #718096;
                        font-size: 14px;
                    }}
                    .stats {{
                        display: inline-flex;
                        align-items: center;
                        gap: 5px;
                        background-color: #edf2f7;
                        padding: 5px 10px;
                        border-radius: 15px;
                        font-size: 12px;
                        color: #4a5568;
                    }}
                    .expand-button {{
                        background-color: #667eea;
                        color: white;
                        border: none;
                        padding: 8px 16px;
                        border-radius: 4px;
                        cursor: pointer;
                        font-size: 12px;
                        margin-top: 10px;
                    }}
                    .expand-button:hover {{
                        background-color: #5a6fd8;
                    }}
                    @media (max-width: 600px) {{
                        .container {{
                            padding: 20px;
                        }}
                    }}
                </style>
            </head>
            <body>
                <div class="container">
                    <div class="original-format">
{intro_section}
                    </div>
                    
                    <div class="summary-content">
                        {self.format_summary_html(summary)}
                    </div>
                    
                    <div class="section-title">
                        📝 Full Transcript
                        <span class="stats">📏 {len(transcript):,} characters</span>
                    </div>
                    <div class="transcript-section">
                        <div class="transcript-content">
                            {self.format_transcript_html(transcript)}
                        </div>
                        <button class="expand-button" onclick="this.previousElementSibling.style.maxHeight='none'; this.style.display='none';">
                            📖 Show Full Transcript
                        </button>
                    </div>
                    
                    <div class="footer">
                        <p>🔄 <strong>Automated by Till</strong></p>
                        <p>🤖 AI Summary: Mistral AI | 🎯 Transcript: OpenAI Whisper</p>
                        <p>⏰ Next check: {(datetime.now() + timedelta(hours=2)).strftime('%H:%M')}</p>
                    </div>
                </div>
            </body>
            </html>
            """
            
            # Create plain text version with original format
            plain_text = f"""{intro_section}

{summary}

============================================================
📝 FULL TRANSCRIPT ({len(transcript)} characters)
============================================================

{transcript[:2000]}{"..." if len(transcript) > 2000 else ""}

---
🔄 Automated by Till
🤖 AI Summary: Mistral AI | 🎯 Transcript: OpenAI Whisper
⏰ Next check: {(datetime.now() + timedelta(hours=2)).strftime('%H:%M')}
"""
            
            # Attach both HTML and plain text versions
            msg.attach(MIMEText(plain_text, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))
            
            with smtplib.SMTP("smtp.gmail.com", 587) as server:
                server.starttls()
                server.login(email_from, email_password)
                server.send_message(msg)
                
            logger.info(f"✅ Email sent to {email_to}")
            return True
            
        except Exception as e:
            logger.error(f"Email error: {e}")
            return False

    def format_summary_html(self, summary):
        """Convert plain text summary to formatted HTML"""
        if not summary:
            return "<p>No summary available</p>"
        
        # Convert markdown-style formatting to HTML
        html_summary = summary
        
        # Convert headers
        html_summary = re.sub(r'### (.*)', r'<h3>\1</h3>', html_summary)
        html_summary = re.sub(r'## (.*)', r'<h3>\1</h3>', html_summary)
        html_summary = re.sub(r'# (.*)', r'<h3>\1</h3>', html_summary)
        
        # Convert bold text
        html_summary = re.sub(r'\*\*(.*?)\*\*', r'<strong>\1</strong>', html_summary)
        
        # Convert italic text
        html_summary = re.sub(r'\*(.*?)\*', r'<em>\1</em>', html_summary)
        
        # Convert bullet points
        lines = html_summary.split('\n')
        formatted_lines = []
        in_list = False
        
        for line in lines:
            line = line.strip()
            if line.startswith('- ') or line.startswith('• ') or line.startswith('* '):
                if not in_list:
                    formatted_lines.append('<ul>')
                    in_list = True
                formatted_lines.append(f'<li>{line[2:]}</li>')
            else:
                if in_list:
                    formatted_lines.append('</ul>')
                    in_list = False
                if line:
                    formatted_lines.append(f'<p>{line}</p>')
        
        if in_list:
            formatted_lines.append('</ul>')
        
        return '\n'.join(formatted_lines)

    def format_transcript_html(self, transcript):
        """Format transcript for HTML display"""
        if not transcript:
            return "<p>No transcript available</p>"
        
        # Split into paragraphs (every ~500 characters at sentence boundaries)
        paragraphs = []
        current_paragraph = ""
        sentences = re.split(r'(?<=[.!?])\s+', transcript)
        
        for sentence in sentences:
            if len(current_paragraph) + len(sentence) > 500 and current_paragraph:
                paragraphs.append(current_paragraph.strip())
                current_paragraph = sentence + " "
            else:
                current_paragraph += sentence + " "
        
        if current_paragraph:
            paragraphs.append(current_paragraph.strip())
        
        # Convert to HTML paragraphs
        html_paragraphs = [f"<p>{para}</p>" for para in paragraphs if para.strip()]
        
        return '\n'.join(html_paragraphs)

    def save_summary_file(self, title, summary, transcript, episode_info):
        """Save summary to file with original format"""
        safe_title = "".join(c for c in title if c.isalnum() or c in (' ', '-', '_')).strip()[:50]
        timestamp = datetime.now().strftime("%Y%m%d_%H%M")
        filename = f"{timestamp}_{safe_title}.txt"
        filepath = os.path.join(DIRS["transcripts"], filename)
        
        content = f"""🎙️ NEW FINANCIAL PODCAST PROCESSED
📌 Title: {title}
🏢 Source: {episode_info.get('feed', 'Unknown')}
📅 Published: {episode_info.get('published', 'Unknown')}
🕐 Processed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
============================================================
🤖 AI SUMMARY
============================================================

{summary}

============================================================
📝 FULL TRANSCRIPT ({len(transcript)} characters)
============================================================

{transcript}

---
🔄 Automated by Till
🤖 AI Summary: Mistral AI | 🎯 Transcript: OpenAI Whisper
"""
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        
        logger.info(f"💾 Saved: {filename}")

    def process_episode(self, entry, audio_url, feed_name):
        """Process a single episode"""
        title = entry.title
        published = entry.get('published', 'Unknown')
        
        logger.info(f"🎙️ Processing: {title}")
        
        episode_hash = self.get_episode_hash(audio_url, title)
        audio_file = os.path.join(DIRS["downloads"], f"{episode_hash}.mp3")
        
        try:
            # Download and transcribe
            if not self.download_audio(audio_url, audio_file):
                return False
            
            transcript = self.transcribe_audio(audio_file)
            if not transcript:
                return False
            
            # Generate summary
            summary = self.generate_ai_summary(transcript, title)
            
            # Save and email
            episode_info = {
                'title': title,
                'published': published,
                'feed': feed_name,
                'hash': episode_hash
            }
            
            self.save_summary_file(title, summary, transcript, episode_info)
            
            if self.send_email(title, summary, transcript, published, feed_name):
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

    def process_feed(self, feed_name, feed_url):
        """Process RSS feed"""
        try:
            logger.info(f"🔍 Checking: {feed_name}")
            
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                logger.warning(f"No episodes found for {feed_name}")
                return False
            
            processed_count = 0
            
            for entry in feed.entries[:2]:  # Check latest 2 episodes
                title = entry.title
                published = entry.get('published', 'Unknown')
                
                # Skip if not recent
                if not self.is_recent_episode(published):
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
                    continue
                
                # Check if already processed
                episode_hash = self.get_episode_hash(audio_url, title)
                if episode_hash in self.processed:
                    continue
                
                # Process episode
                if self.process_episode(entry, audio_url, feed_name):
                    self.processed.append(episode_hash)
                    processed_count += 1
                    self.new_episodes += 1
                    self.save_processed()
                    time.sleep(2)  # Rate limiting
                
            return processed_count > 0
            
        except Exception as e:
            logger.error(f"Error processing feed {feed_name}: {e}")
            return False

    def run(self):
        """Main execution"""
        logger.info("🚀 Starting podcast pipeline...")
        start_time = datetime.now()
        
        for feed_name, feed_url in RSS_FEEDS.items():
            try:
                self.process_feed(feed_name, feed_url)
                time.sleep(5)  # Rate limiting between feeds
            except Exception as e:
                logger.error(f"Error with feed {feed_name}: {e}")
        
        self.save_processed()
        duration = datetime.now() - start_time
        logger.info(f"🎯 Pipeline complete: {self.new_episodes} new episodes in {duration}")
        
        return self.new_episodes

def main():
    """Main function"""
    processor = PodcastProcessor()
    return processor.run()

if __name__ == "__main__":
    main()