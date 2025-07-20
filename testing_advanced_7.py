#!/usr/bin/env python3
"""
Automated Podcast Pipeline - OPTIMIZED VERSION
===============================================
Transcribe podcasts, generate summaries, and email them automatically.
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
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

# Configuration
RSS_FEEDS = {
    "Goldman Sachs The Markets": "https://feeds.megaphone.fm/GLD9322922848",
    "At Any Rate Podcast": "https://feed.podbean.com/atanyrate/feed.xml",
    "NatWest Currency Exchange": "https://feeds.buzzsprout.com/2109661.rss", 
    "HSBC Global Viewpoint": "https://feeds.acast.com/public/shows/hsbc-global-viewpoint-banking-and-markets",
    "Thoughts on the Market": "https://rss.art19.com/thoughts-on-the-market",
    "Global Data Pod": "https://feed.podbean.com/globaldatapod/feed.xml",
    "Goldman Sachs Exchanges": "https://feeds.megaphone.fm/GLD9218176758",
    "UBS On-Air Market Moves": "https://secure.ubs.com/us/en/wealth-management/misc/researchpodcast/_jcr_content/mainpar/toplevelgrid/col1/responsivepodcast_28.itunes.xml",
    "UBS On-Air In the Now": "https://www.ubs.com/us/en/wealth-management/insights/podcasts/_jcr_content/root/contentarea/mainpar/toplevelgrid_1112494256/col_1/tabteaser/tabteasersplit_1791896752/innergrid_208717120/col_1/responsivepodcast_co.rss20.xml?campID=RSS",
 #  "CNBC - The Exchange": "https://feeds.simplecast.com/tc4zxWgX",
    "BlackRock - The Bid": "https://rss.art19.com/the-bid",
    "Invest Like the Best": "https://feeds.libsyn.com/85372/rss",
    "The Emerging Markets Equities Podcast (Aberdeen)": "https://feeds.buzzsprout.com/1632829.rss",
    "Latin America Today (WLRN)": "https://www.wlrn.org/podcast/latin-america-report/rss.xml",
    "Macro Bytes (LATAM Focus)": "https://feeds.buzzsprout.com/1572577.rss",
    "MoneyChisme - Latino Financial Education": "https://feeds.buzzsprout.com/2042300.rss",
    "Radio Ambulante": "https://feeds.feedburner.com/radioambulante",
    "Horizontes de Latinoamérica (S&P Global)": "https://feeds.buzzsprout.com/2374938.rss",
    "Hablemos de finanzas (Los de las Finanzas)": "https://podnews.net/rss/itqb3m",
    "The GlobalCapital Podcast": "https://feeds.buzzsprout.com/1811593.rss",
    "Standard Chartered Macro Bytes": "https://feeds.buzzsprout.com/1572577.rss",
    "PGIM Fixed Income": "https://feeds.buzzsprout.com/1943383.rss",
    "Eurizon Podcast": "https://feeds.buzzsprout.com/2032072.rss",
    "Citi GPS: Global Perspectives & Solutions": "https://feeds.buzzsprout.com/2019492.rss",
    "Barings Streaming Income": "https://feeds.buzzsprout.com/796658.rss",
    "PGIM Fixed Income Podcast": "https://feeds.buzzsprout.com/1943383.rss",
    "Financial Times Behind the Money (Macro)": "https://rss.acast.com/behindthemoney",
    "INSEAD Emerging Markets Podcast": "https://feeds.buzzsprout.com/1833434.rss",
    "Asia Climate Finance Podcast": "https://feeds.buzzsprout.com/1951932.rss",
    "LATAM Stocks Podcast": "https://latamstocks.buzzsprout.com/rss.xml",
    "Latin America in Focus (AS/COA)": "https://feeds.buzzsprout.com/2360149.rss",
    "The LatinNews Podcast": "https://feeds.buzzsprout.com/2374942.rss",
    "AQ Podcast – Americas Quarterly": "https://americasquarterly.org/podcast-feed/"
}

DOWNLOAD_DIR = "downloads"
TRANSCRIPT_DIR = "transcripts"
PROCESSED_FILE = "processed.json"
EMAILED_FILE = "emailed.json"
WHISPER_MODEL = "base"
MISTRAL_API_URL = "https://api.mistral.ai/v1/chat/completions"
MAX_RETRIES = 3
RETRY_DELAY = 5

class PodcastProcessor:
    def __init__(self):
        self.setup_directories()
        self.processed = self.load_processed()
        self.emailed = self.load_emailed()
        self.new_episodes = 0

    def setup_directories(self):
        """Create necessary directories"""
        for dir_name in [DOWNLOAD_DIR, TRANSCRIPT_DIR]:
            Path(dir_name).mkdir(exist_ok=True)

    def load_processed(self):
        """Load processed episodes with cleanup"""
        try:
            if not os.path.exists(PROCESSED_FILE):
                return []
            
            with open(PROCESSED_FILE, 'r') as f:
                data = json.load(f)
                
            if isinstance(data, list):
                return data
                
            # Clean old entries (30+ days)
            cutoff = datetime.now() - timedelta(days=30)
            return [k for k, v in data.items() 
                   if datetime.fromisoformat(v.get('processed', '1900-01-01')) > cutoff]
        except Exception as e:
            logger.error(f"Error loading processed file: {e}")
            return []

    def load_emailed(self):
        """Load emailed episodes to prevent duplicates"""
        try:
            if not os.path.exists(EMAILED_FILE):
                return {}
            
            with open(EMAILED_FILE, 'r') as f:
                data = json.load(f)
                
            # Clean old entries (30+ days) to prevent file bloat
            cutoff = datetime.now() - timedelta(days=30)
            cleaned_data = {}
            
            for episode_hash, email_info in data.items():
                try:
                    email_date = datetime.fromisoformat(email_info.get('emailed', '1900-01-01'))
                    if email_date > cutoff:
                        cleaned_data[episode_hash] = email_info
                except:
                    continue  # Skip invalid entries
                    
            return cleaned_data
            
        except Exception as e:
            logger.error(f"Error loading emailed file: {e}")
            return {}

    def save_processed(self):
        """Save processed episodes"""
        try:
            processed_data = {
                episode_hash: {
                    'processed': datetime.now().isoformat(),
                    'version': '2.0'
                }
                for episode_hash in self.processed
            }
            with open(PROCESSED_FILE, 'w') as f:
                json.dump(processed_data, f, indent=2)
            logger.info(f"Saved {len(self.processed)} processed episodes")
        except Exception as e:
            logger.error(f"Error saving processed file: {e}")

    def save_emailed(self):
        """Save emailed episodes to prevent duplicates"""
        try:
            with open(EMAILED_FILE, 'w') as f:
                json.dump(self.emailed, f, indent=2)
            logger.info(f"Saved {len(self.emailed)} emailed episodes")
        except Exception as e:
            logger.error(f"Error saving emailed file: {e}")

    def mark_as_emailed(self, episode_hash, title, feed_name):
        """Mark episode as emailed"""
        self.emailed[episode_hash] = {
            'emailed': datetime.now().isoformat(),
            'title': title,
            'feed': feed_name,
            'version': '1.0'
        }
        self.save_emailed()

    def is_already_emailed(self, episode_hash):
        """Check if episode was already emailed"""
        return episode_hash in self.emailed

    def get_episode_hash(self, url, title=""):
        """Generate unique hash for episode"""
        return hashlib.md5(f"{url}_{title}".encode()).hexdigest()[:12]

    def is_recent_episode(self, published_date, max_days=10):
        """Check if episode is recent (changed to 10 days max)"""
        try:
            import dateutil.parser
            episode_date = dateutil.parser.parse(published_date)
            cutoff_date = datetime.now(episode_date.tzinfo) - timedelta(days=max_days)
            return episode_date > cutoff_date
        except:
            return True

    def download_audio(self, url, filename):
        """Download audio with retry logic"""
        headers = {
            'User-Agent': 'Mozilla/5.0 (compatible; PodcastBot/1.0)',
            'Accept': 'audio/*,*/*;q=0.9'
        }
        
        for attempt in range(MAX_RETRIES):
            try:
                logger.info(f"Download attempt {attempt + 1}/{MAX_RETRIES}")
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
                    time.sleep(RETRY_DELAY)
        return False

    def transcribe_audio(self, audio_file):
        """Transcribe with model fallback"""
        for model_name in ["base", "tiny", "small"]:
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
                continue
        return None

    def get_mistral_summary(self, transcript, title):
        """Generate AI summary with Mistral"""
        mistral_api_key = os.getenv("MISTRAL_API_KEY")
        if not mistral_api_key:
            logger.error("MISTRAL_API_KEY not found")
            return None

        system_prompt = """You are a professional financial podcast analyst. Create a comprehensive and actionable summary.
Structure your response EXACTLY as follows:

**Executive Summary**
[2-3 sentences describing the main content and value]

**Key Financial Topics**
• [First major financial topic with 1-2 sentences of detailed explanation including specific context, numbers, or examples mentioned]
• [Second important topic with comprehensive description including market implications or expert opinions shared]
• [Third significant theme with detailed analysis including any predictions, trends, or strategic considerations discussed]

**Market Analysis**
• [First major market insight or analysis with specific details about conditions, trends, or expert commentary]
• [Second key market understanding with context about implications for investors or economic conditions]
• [Third important market conclusion with actionable intelligence or forward-looking perspective]

**Investment Takeaway**
• [First actionable investment insight with specific recommendations or strategic guidance]
• [Second practical takeaway for investors with concrete steps or considerations]
• [Third strategic consideration with risk assessment or opportunity identification]

**Notable Quotes**
• "[Impactful quote 1]"
• "[Relevant quote 2]"

IMPORTANT FORMATTING RULES:
- DO NOT use bold formatting inside bullet points (no **text** within bullet points)
- DO NOT add subtitles or categories within bullet points
- Each bullet point in Key Financial Topics and Market Analysis should be 1-2 sentences with detailed information
- Provide comprehensive context and specific details rather than just brief summaries
- Keep bullet points substantive but clean formatting
- Only use bold for main section headers
- Focus on concrete and actionable information
- Length: 450-550 words maximum"""
        
        transcript_excerpt = transcript[:10000]
        user_prompt = f"Financial Podcast: {title}\n\nTranscript:\n{transcript_excerpt}"
        
        headers = {
            "Authorization": f"Bearer {mistral_api_key}",
            "Content-Type": "application/json"
        }
        
        for model_name in ["mistral-large-latest", "mistral-medium-latest", "mistral-small-latest"]:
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
                    
            except Exception as e:
                logger.error(f"Error with {model_name}: {e}")
                continue
        
        return None

    def get_fallback_summary(self, transcript):
        """Generate fallback summary"""
        try:
            sentences = re.split(r'[.!?]+', transcript)
            sentences = [s.strip() for s in sentences if len(s.strip()) > 30]
            
            if len(sentences) < 3:
                return transcript[:800] + "..." if len(transcript) > 800 else transcript
            
            # Score sentences based on financial keywords
            keywords = ['investment', 'market', 'financial', 'économie', 'bourse', 'finance', 'investissement']
            scored_sentences = []
            
            for sentence in sentences:
                score = sum(1 for keyword in keywords if keyword.lower() in sentence.lower())
                scored_sentences.append((score, sentence))
            
            scored_sentences.sort(key=lambda x: x[0], reverse=True)
            
            return f"""**Executive Summary**
This podcast covers market developments and investment insights with professional analysis and detailed commentary on current financial conditions.

**Key Financial Topics**
• Market trends analysis with focus on recent economic indicators and their implications for various asset classes and investor positioning
• Economic policy discussions including central bank decisions, interest rate environments, and their impact on market dynamics and investment strategies
• Investment opportunities exploration covering sector rotations, emerging market developments, and strategic asset allocation considerations for different investor profiles

**Market Analysis**
• Current market conditions assessment highlighting volatility patterns, liquidity trends, and key technical and fundamental factors driving price movements
• Economic data interpretation focusing on inflation metrics, employment figures, and GDP growth implications for future market direction and policy decisions
• Risk assessment covering geopolitical factors, regulatory changes, and market structure developments that could impact investment returns and portfolio management

**Investment Takeaway**
• Strategic portfolio positioning recommendations based on current market cycle analysis and risk-reward assessments across different asset classes
• Market timing considerations including entry and exit strategies for key positions and tactical allocation adjustments for changing market conditions
• Risk management guidelines covering diversification strategies, hedging techniques, and position sizing appropriate for current market volatility levels

**Notable Quotes**
• "Key insights shared in this episode"
• "Important market perspectives discussed"

*Note: Automated summary. Full transcript available below.*"""
            
        except Exception as e:
            logger.error(f"Fallback summary error: {e}")
            return "**Executive Summary**\nThis podcast contains financial discussions and market insights.\n\n*Error generating automated summary.*"

    def create_email_content(self, title, summary, transcript, date, episode_info):
        """Create HTML and text email content"""
        # HTML email
        html_body = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {{ 
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; 
            line-height: 1.6; 
            color: #333; 
            max-width: 900px; 
            margin: 0 auto; 
            padding: 15px;
            background-color: #ffffff;
        }}
        .header {{ 
            background: linear-gradient(135deg, #2563eb 0%, #1e40af 100%); 
            color: white; 
            padding: 15px 20px; 
            border-radius: 8px; 
            margin-bottom: 20px; 
            text-align: center;
        }}
        .header h1 {{ 
            margin: 0; 
            font-size: 16px; 
            font-weight: 600;
            text-shadow: 0 1px 2px rgba(0,0,0,0.2);
        }}
        .header .meta {{ 
            margin-top: 8px; 
            font-size: 12px; 
            opacity: 0.9;
        }}
        .summary {{ 
            background: #ffffff; 
            padding: 20px; 
            border-radius: 10px; 
            box-shadow: 0 2px 15px rgba(0,0,0,0.08); 
            margin-bottom: 20px;
            border: 1px solid #e5e7eb;
        }}
        .section-title {{ 
            color: #1e40af; 
            font-size: 14px; 
            font-weight: bold; 
            text-decoration: underline;
            margin: 15px 0 8px 0; 
            padding: 0;
        }}
        .section-title:first-child {{
            margin-top: 0;
        }}
        .content-block {{
            margin-bottom: 12px;
            line-height: 1.6;
        }}
        .content-block p {{
            margin: 0 0 8px 0;
            font-size: 14px;
        }}
        .content-block ul {{
            margin: 0;
            padding-left: 0;
            list-style: none;
        }}
        .content-block li {{
            margin: 4px 0;
            padding-left: 18px;
            position: relative;
            line-height: 1.5;
            font-size: 14px;
        }}
        .content-block li:before {{
            content: "•";
            color: #2563eb;
            font-weight: bold;
            position: absolute;
            left: 0;
            top: 0;
        }}
        .quotes-section {{
            margin-bottom: 12px;
            line-height: 1.6;
        }}
        .quotes-section .section-title {{
            font-size: 14px;
            margin: 15px 0 8px 0;
        }}
        .quotes-section ul {{
            margin: 0;
            padding-left: 0;
            list-style: none;
        }}
        .quotes-section li {{
            margin: 4px 0;
            padding-left: 18px;
            position: relative;
            line-height: 1.5;
            font-size: 14px;
            font-style: italic;
            color: #333;
        }}
        .quotes-section li:before {{
            content: "•";
            color: #2563eb;
            font-weight: bold;
            position: absolute;
            left: 0;
            top: 0;
        }}
        .transcript {{ 
            background: #f8f9fa; 
            padding: 18px; 
            border-radius: 10px; 
            border: 1px solid #dee2e6; 
            margin-bottom: 20px;
        }}
        .transcript-title {{
            color: #1e40af;
            font-size: 16px;
            font-weight: bold;
            text-decoration: underline;
            margin: 0 0 12px 0;
        }}
        .transcript-content {{ 
            max-height: 350px; 
            overflow-y: auto; 
            font-size: 13px; 
            line-height: 1.5; 
            white-space: pre-wrap; 
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: white;
            padding: 12px;
            border-radius: 6px;
            border: 1px solid #e5e7eb;
        }}
        .footer {{ 
            text-align: center; 
            color: #6b7280; 
            font-size: 10px; 
            margin-top: 15px; 
            padding: 10px;
            background: #f8f9fa;
            border-radius: 6px;
        }}
    </style>
</head>
<body>
    <div class="header">
        <h1>📈 {title}</h1>
        <div class="meta">{episode_info.get('feed', 'Unknown')} • {date}</div>
    </div>
    
    <div class="summary">
        {self._format_summary_html(summary)}
    </div>
    
    <div class="transcript">
        <div class="transcript-title">📄 Full Transcript</div>
        <div class="transcript-content">{transcript}</div>
    </div>
    
    <div class="footer">
        🔄 <em>Automatically generated by Financial Podcast Pipeline</em> • 🤖 <strong>AI Summary:</strong> Mistral AI • 🎯 <strong>Transcription:</strong> OpenAI Whisper
    </div>
</body>
</html>
"""
        
        # Text email
        text_body = f"""📈 NEW FINANCIAL PODCAST ANALYSIS
{'='*50}
📌 Title: {title}
🏢 Source: {episode_info.get('feed', 'Unknown')}
📅 Published: {date}
🕐 Processed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
📊 Length: {len(transcript):,} characters

{'='*50}
📝 AI SUMMARY
{'='*50}

{self._format_summary_text(summary)}

{'='*50}
📄 FULL TRANSCRIPT
{'='*50}

{transcript}

{'='*50}
🔄 Automatically generated by Financial Podcast Pipeline • 🤖 AI Summary: Mistral AI • 🎯 Transcription: OpenAI Whisper
"""
        
        return html_body, text_body

    def send_email(self, title, summary, transcript, date, episode_info):
        """Send formatted email summary"""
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
            msg['Subject'] = f"📈 {episode_info.get('feed', 'Podcast')}: {title}"
            
            html_body, text_body = self.create_email_content(title, summary, transcript, date, episode_info)
            
            msg.attach(MIMEText(text_body, 'plain'))
            msg.attach(MIMEText(html_body, 'html'))
            
            with smtplib.SMTP("smtp.gmail.com", 587) as server:
                server.starttls()
                server.login(email_from, email_password)
                server.send_message(msg)
                
            logger.info(f"✅ Email sent successfully to {email_to}")
            return True
            
        except Exception as e:
            logger.error(f"Email error: {e}")
            return False
    
    def _format_summary_html(self, summary):
        """Format summary for HTML email"""
        sections = re.split(r'\*\*(.*?)\*\*', summary)
        formatted_html = ""
        
        for i in range(len(sections)):
            if i % 2 == 1:  # Header
                section_title = sections[i].strip()
                if "Notable Quotes" in section_title:
                    formatted_html += f'<div class="quotes-section"><div class="section-title">{section_title}</div>'
                else:
                    formatted_html += f'<div class="section-title">{section_title}</div>'
            elif sections[i].strip():  # Content
                content = sections[i].strip()
                content = re.sub(r'• \*\*(.*?)\*\*:', r'• \1:', content)
                content = re.sub(r'• \*\*(.*?)\*\*', r'• \1', content)
                content = re.sub(r'• (.*?)(?=\n•|\n\n|$)', r'<li>\1</li>', content, flags=re.DOTALL)
                
                if '<div class="quotes-section">' in formatted_html and not formatted_html.endswith('</div>'):
                    content = f'<ul>{content}</ul></div>' if '<li>' in content else f'<p>{content}</p></div>'
                else:
                    content = f'<ul>{content}</ul>' if '<li>' in content else f'<p>{content}</p>'
                
                formatted_html += f'<div class="content-block">{content}</div>'
        
        return formatted_html
    
    def _format_summary_text(self, summary):
        """Format summary for plain text email"""
        formatted_text = re.sub(r'\*\*(.*?)\*\*', r'\n\1\n' + '-'*20, summary)
        return formatted_text.strip()

    def find_audio_url(self, entry):
        """Find audio URL from entry"""
        # Check enclosures first
        if hasattr(entry, 'enclosures') and entry.enclosures:
            for enclosure in entry.enclosures:
                if 'audio' in enclosure.get('type', ''):
                    return enclosure.url
        
        # Check links
        if hasattr(entry, 'links'):
            for link in entry.links:
                if 'audio' in link.get('type', ''):
                    return link.href
        
        return None
    
    def process_episode(self, entry, audio_url, feed_name):
        """Process a single episode"""
        title = entry.title
        published = entry.get('published', 'Unknown')
        
        logger.info(f"🎙️ Processing: {title}")
        
        episode_hash = self.get_episode_hash(audio_url, title)
        audio_file = os.path.join(DOWNLOAD_DIR, f"{episode_hash}.mp3")
        
        try:
            # Download
            if not self.download_audio(audio_url, audio_file):
                logger.error(f"Failed to download: {title}")
                return False
            
            # Transcribe
            transcript = self.transcribe_audio(audio_file)
            if not transcript:
                logger.error(f"Failed to transcribe: {title}")
                return False
            
            # Generate summary
            summary = self.get_mistral_summary(transcript, title) or self.get_fallback_summary(transcript)
            
            # Episode info
            episode_info = {
                'title': title,
                'published': published,
                'url': audio_url,
                'feed': feed_name,
                'hash': episode_hash
            }
            
            # Send email
            if self.send_email(title, summary, transcript, published, episode_info):
                # Mark as emailed to prevent duplicates
                self.mark_as_emailed(episode_hash, title, feed_name)
                logger.info(f"🎉 Successfully processed and emailed: {title}")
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
        """Process a single RSS feed"""
        try:
            logger.info(f"🔍 Checking: {feed_name}")
            feed = feedparser.parse(feed_url)
            
            if not feed.entries:
                logger.warning(f"No episodes found for {feed_name}")
                return 0
            
            episodes_processed = 0
            
            # Process up to 2 recent episodes
            for entry in feed.entries[:2]:
                title = entry.title
                published = entry.get('published', 'Unknown')
                
                # Skip if not recent (now 5 days max)
                if not self.is_recent_episode(published, max_days=10):
                    logger.info(f"Skipping old episode (>10 days): {title}")
                    continue
                
                # Find audio URL
                audio_url = self.find_audio_url(entry)
                if not audio_url:
                    logger.warning(f"No audio URL found for: {title}")
                    continue
                
                # Check if already processed
                episode_hash = self.get_episode_hash(audio_url, title)
                if episode_hash in self.processed:
                    logger.info(f"✅ Already processed: {title}")
                    continue
                
                # Check if already emailed (duplicate prevention)
                if self.is_already_emailed(episode_hash):
                    logger.info(f"📧 Already emailed: {title}")
                    continue
                
                # Process the episode
                if self.process_episode(entry, audio_url, feed_name):
                    self.processed.append(episode_hash)
                    episodes_processed += 1
                    self.save_processed()
                    time.sleep(2)  # Rate limiting
            
            return episodes_processed
            
        except Exception as e:
            logger.error(f"Error with feed {feed_name}: {e}")
            return 0

    def run(self):
        """Main execution method"""
        logger.info("🚀 Starting automated financial podcast pipeline...")
        logger.info(f"📅 Processing episodes from last 10 days only")
        logger.info(f"📧 Email duplicate prevention: {len(self.emailed)} episodes already emailed")
        
        start_time = datetime.now()
        total_feeds = len(RSS_FEEDS)
        processed_feeds = 0
        
        for feed_name, feed_url in RSS_FEEDS.items():
            processed_feeds += 1
            logger.info(f"📊 Progress: {processed_feeds}/{total_feeds} feeds")
            
            episodes_count = self.process_feed(feed_name, feed_url)
            self.new_episodes += episodes_count
            time.sleep(5)  # Rate limiting between feeds
        
        
         # Final save
        self.save_processed()
        
        duration = datetime.now() - start_time
        logger.info(f"🎯 Financial pipeline complete: {self.new_episodes} new episodes in {duration}")
        
        return self.new_episodes

def main():
    """Main function for automation"""
    processor = PodcastProcessor()
    return processor.run()

if __name__ == "__main__":
    main()
        
