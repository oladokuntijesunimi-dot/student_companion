import streamlit as st
from pypdf import PdfReader
import asyncio
import edge_tts
import hashlib
import json
import os
import time
from io import BytesIO
from urllib.parse import parse_qs, urlparse
from typing import Optional
from groq import Groq
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from youtube_transcript_api import YouTubeTranscriptApi

# --- API CONFIGURATION ---
# Replace this placeholder with your real Groq API key for shared app access.
GROQ_API_KEY ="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"

# --- 1. PAGE CONFIGURATION (Must be first) ---
st.set_page_config(
    page_title="Student companion",
    page_icon="📚",
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- 2. INITIALIZE SESSION STATE ---
if 'stats' not in st.session_state:
    st.session_state.stats = {'notes': 0, 'chats': 0, 'podcasts': 0, 'quizzes': 0}
elif 'quizzes' not in st.session_state.stats:
    st.session_state.stats['quizzes'] = 0
if 'chat_history' not in st.session_state:
    st.session_state.chat_history = []
if 'saved_audio_bytes' not in st.session_state:
    st.session_state.saved_audio_bytes = None
if 'saved_audio_name' not in st.session_state:
    st.session_state.saved_audio_name = "voice_recording.wav"
if 'saved_audio_hash' not in st.session_state:
    st.session_state.saved_audio_hash = None
if 'recording_mode' not in st.session_state:
    st.session_state.recording_mode = False

# --- 3. MODERN CUSTOM CSS ---
st.markdown("""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
    
    .main {
        font-family: 'Inter', sans-serif;
    }
    
    .main-header {
        font-size: 2.8rem;
        font-weight: 700;
        background: linear-gradient(135deg, #667eea 0%, #764ba2 50%, #f093fb 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin-bottom: 0.5rem;
        letter-spacing: -0.5px;
    }
    
    .subtitle {
        font-size: 1.1rem;
        color: #6b7280;
        margin-bottom: 2rem;
        font-weight: 400;
    }
    
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #f9fafb 0%, #ffffff 100%);
        border-right: 1px solid #e5e7eb;
    }
    
    .stButton>button {
        width: 100%;
        border-radius: 10px;
        font-weight: 600;
        padding: 0.6rem 1.2rem;
        font-size: 0.95rem;
        transition: all 0.3s ease;
        border: none;
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: white;
        box-shadow: 0 4px 6px rgba(102, 126, 234, 0.2);
    }
    
    .stButton>button:hover {
        transform: translateY(-2px);
        box-shadow: 0 6px 12px rgba(102, 126, 234, 0.3);
    }
    
    [data-testid="stMetricValue"] {
        font-size: 1.8rem;
        font-weight: 700;
        color: #667eea;
    }
    
    [data-testid="stMetricLabel"] {
        font-size: 0.85rem;
        color: #6b7280;
        font-weight: 500;
    }
    
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
        background-color: #f9fafb;
        padding: 0.5rem;
        border-radius: 12px;
    }
    
    .stTabs [data-baseweb="tab"] {
        border-radius: 8px;
        padding: 0.6rem 1.5rem;
        font-weight: 600;
        font-size: 0.95rem;
    }
    
    .stTabs [aria-selected="true"] {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        color: white;
    }
    
    .feature-card {
        background: linear-gradient(135deg, #f9fafb 0%, #ffffff 100%);
        border-radius: 12px;
        padding: 1.5rem;
        border: 1px solid #e5e7eb;
        margin-bottom: 1rem;
    }
    
    .feature-card h3 {
        color: #667eea;
        font-size: 1.2rem;
        margin-bottom: 0.5rem;
        font-weight: 600;
    }
    
    .feature-card p {
        color: #6b7280;
        font-size: 0.95rem;
        line-height: 1.6;
    }
    
    .success-badge {
        display: inline-block;
        padding: 0.25rem 0.75rem;
        background: linear-gradient(135deg, #10b981 0%, #059669 100%);
        color: white;
        border-radius: 20px;
        font-size: 0.85rem;
        font-weight: 600;
    }
    </style>
""", unsafe_allow_html=True)

# --- 4. HELPER FUNCTIONS ---

def generate_with_retry(client, prompt: str, model: str, max_retries: int = 3) -> Optional[str]:
    """Generate content with retry logic."""
    for attempt in range(max_retries):
        try:
            chat_completion = client.chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model=model,
                temperature=0.7,
                max_tokens=2048,
                top_p=1,
                stream=False,
            )
            return chat_completion.choices[0].message.content
            
        except Exception as e:
            error_text = str(e).lower()
            if "invalid_api_key" in error_text or "invalid api key" in error_text:
                st.error("Invalid API key. Update `GROQ_API_KEY` at the top of `app.py`.")
                return None
            if "rate limit" in error_text:
                time.sleep(5)
            elif attempt < max_retries - 1:
                wait_time = 2 ** attempt
                st.warning(f"Retrying in {wait_time}s... (Attempt {attempt + 1}/{max_retries})")
                time.sleep(wait_time)
            else:
                st.error(f"Error: {str(e)}")
                return None
    return None


def extract_pdf_text(uploaded_file) -> str:
    """Extract text from PDF."""
    try:
        reader = PdfReader(uploaded_file)
        return "".join([page.extract_text() or "" for page in reader.pages]).strip()
    except Exception as e:
        st.error(f"Error reading PDF: {str(e)}")
        return ""


def chunk_text(text: str, max_chars: int = 10000) -> str:
    """Limit text length."""
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n\n[Content truncated...]"


def notes_to_pdf_bytes(text: str) -> bytes:
    """Convert note text to a simple downloadable PDF."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    page_width, page_height = letter
    left_margin = 50
    top_margin = page_height - 50
    line_height = 14

    text_obj = pdf.beginText(left_margin, top_margin)
    text_obj.setFont("Helvetica", 11)

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line:
            text_obj.textLine("")
            continue

        remaining = line
        while remaining:
            chunk = remaining[:110]
            remaining = remaining[110:]
            text_obj.textLine(chunk)

            if text_obj.getY() < 50:
                pdf.drawText(text_obj)
                pdf.showPage()
                text_obj = pdf.beginText(left_margin, top_margin)
                text_obj.setFont("Helvetica", 11)

    pdf.drawText(text_obj)
    pdf.save()
    buffer.seek(0)
    return buffer.getvalue()


def extract_youtube_video_id(url: str) -> Optional[str]:
    """Extract a video ID from common YouTube URL formats."""
    try:
        parsed = urlparse(url.strip())
        host = parsed.netloc.lower()

        if "youtube.com" in host:
            query = parse_qs(parsed.query)
            if "v" in query and query["v"]:
                return query["v"][0]
            if parsed.path.startswith("/shorts/"):
                return parsed.path.split("/shorts/")[-1].split("/")[0]
            if parsed.path.startswith("/embed/"):
                return parsed.path.split("/embed/")[-1].split("/")[0]

        if "youtu.be" in host:
            return parsed.path.lstrip("/").split("/")[0]
    except Exception:
        return None
    return None


def extract_youtube_transcript(url: str) -> str:
    """Fetch transcript text from a YouTube URL."""
    video_id = extract_youtube_video_id(url)
    if not video_id:
        st.error("Invalid YouTube URL. Please paste a valid video link.")
        return ""

    try:
        api = YouTubeTranscriptApi()
        transcript = api.fetch(video_id, languages=("en", "en-US", "en-GB"))
        return " ".join(item.text for item in transcript).strip()
    except Exception as e:
        st.error(f"Could not fetch transcript: {str(e)}")
        return ""


def transcribe_audio_recording(client, audio_bytes: bytes, filename: str = "recording.wav") -> str:
    """Transcribe recorded audio into plain text using Groq Whisper."""
    try:
        if not audio_bytes:
            return ""
        response = client.audio.transcriptions.create(
            model="whisper-large-v3-turbo",
            file=(filename, audio_bytes),
            response_format="verbose_json",
            language="en",
        )
        if isinstance(response, str):
            return response.strip()
        if hasattr(response, "text"):
            return (response.text or "").strip()
        if isinstance(response, dict):
            return str(response.get("text", "")).strip()
        return str(response).strip()
    except Exception as e:
        st.error(f"Could not transcribe audio: {str(e)}")
        return ""


# --- 5. SIDEBAR ---
with st.sidebar:
    st.markdown("### 🔐 API Configuration")
    configured_api_key = GROQ_API_KEY.strip()
    has_embedded_api_key = (
        bool(configured_api_key)
        and configured_api_key != "gsk_your_groq_api_key_here"
    )
    
    api_key_input = configured_api_key if has_embedded_api_key else ""
    
    # Initialize client variable
    client = None
    api_valid = False
    
    if api_key_input:
        try:
            api_key = api_key_input.strip()
            client = Groq(api_key=api_key)
            # Validate key with a lightweight API call.
            client.models.list()
            st.markdown('<span class="success-badge">✓ Connected</span>', unsafe_allow_html=True)
            api_valid = True
        except Exception as e:
            st.error("❌ Invalid API key")
            with st.expander("Need help?"):
                st.markdown("""
                **Common issues:**
                - Key should start with `gsk_`
                - No spaces before/after
                - Copy the complete key
                
                [Get a new key →](https://console.groq.com/)
                """)
    else:
        st.info("💡 Add your Groq API key at the top of `app.py`, or paste one here.")
    

    st.markdown("---")
    st.toggle(
        "Recording Mode (Lock other controls)",
        key="recording_mode",
        help="Turn this on before recording. It disables other controls so recording is not interrupted by reruns.",
    )
    ui_locked_for_recording = st.session_state.recording_mode and not bool(st.session_state.saved_audio_bytes)
    if ui_locked_for_recording:
        st.warning("Recording mode is ON. Finish and save the voice note before using other controls.")
    
    # Document Upload
    st.markdown("### 📄 Upload Document")
    uploaded_file = st.file_uploader(
        "Choose a PDF file",
        type=["pdf"],
        help="Upload your study material",
        key="pdf_upload",
        disabled=ui_locked_for_recording,
    )

    youtube_url = st.text_input(
        "Or paste YouTube URL",
        help="Use YouTube transcript as study material",
        placeholder="https://www.youtube.com/watch?v=...",
        key="youtube_url",
        disabled=ui_locked_for_recording,
    )

    audio_recording = st.audio_input(
        "Or record voice note",
        help="Record your voice and convert it to study material",
        key="voice_recording"
    )

    if audio_recording:
        st.session_state.saved_audio_bytes = audio_recording.getvalue()
        st.session_state.saved_audio_name = audio_recording.name or "voice_recording.wav"
        st.session_state.saved_audio_hash = hashlib.md5(st.session_state.saved_audio_bytes).hexdigest()
        if st.session_state.recording_mode:
            st.session_state.recording_mode = False
            st.rerun()
    
    has_saved_audio = bool(st.session_state.saved_audio_bytes)
    
    if uploaded_file:
        file_size = uploaded_file.size / 1024
        st.success(f"**{uploaded_file.name}**")
        st.caption(f"📊 {file_size:.1f} KB")
    if has_saved_audio:
        st.caption("Voice recording ready")
        st.audio(st.session_state.saved_audio_bytes, format="audio/wav")
        if st.button("Clear voice recording", key="clear_voice_recording"):
            st.session_state.saved_audio_bytes = None
            st.session_state.saved_audio_name = "voice_recording.wav"
            st.session_state.saved_audio_hash = None
            st.rerun()
    
    st.markdown("---")
    
    # Settings (only show if API is valid)
    if api_valid:
        st.markdown("### ⚙️ Preferences")
        
        model_options = [
            ("Best Quality", "llama-3.3-70b-versatile"),
            ("Balanced", "llama-3.1-70b-versatile"),
            ("Fastest", "llama-3.1-8b-instant"),
            ("Long Context", "mixtral-8x7b-32768"),
        ]
        
        model_choice = st.selectbox(
            "AI Model",
            options=range(len(model_options)),
            format_func=lambda x: model_options[x][0],
            help="Choose between quality and speed",
            disabled=ui_locked_for_recording,
        )
        model_name = model_options[model_choice][1]
        
        note_style = st.selectbox(
            "Note Style",
            ["📘 Professional", "📝 Concise", "📖 Detailed", "• Bullet Points"],
            help="Choose your preferred note format",
            disabled=ui_locked_for_recording,
        )
        
        voice_options = [
            ("Ava (US Female)", "en-US-AvaNeural"),
            ("Guy (US Male)", "en-US-GuyNeural"),
            ("Sonia (UK Female)", "en-GB-SoniaNeural"),
            ("Natasha (AU Female)", "en-AU-NatashaNeural"),
        ]
        
        voice_choice = st.selectbox(
            "Podcast Voice",
            options=range(len(voice_options)),
            format_func=lambda x: voice_options[x][0],
            help="Select narrator voice",
            disabled=ui_locked_for_recording,
        )
        voice_name = voice_options[voice_choice][1]
        
        st.markdown("---")
        
        # Session Stats
        with st.expander("📊 Session Stats"):
            col_a, col_b, col_c, col_d = st.columns(4)
            with col_a:
                st.metric("Notes", st.session_state.stats['notes'])
            with col_b:
                st.metric("Chats", st.session_state.stats['chats'])
            with col_c:
                st.metric("Audio", st.session_state.stats['podcasts'])
            with col_d:
                st.metric("Quizzes", st.session_state.stats['quizzes'])

# --- 6. MAIN CONTENT ---

# Header
st.markdown('<h1 class="main-header">📚 Student companionAI</h1>', unsafe_allow_html=True)
st.markdown('<p class="subtitle">Transform your study materials with AI-powered notes, chat, and podcasts</p>', unsafe_allow_html=True)

# Check if API key is valid and file is uploaded
if not api_valid:
    st.info("Add your Groq API key at the top of `app.py` to get started.")
    
    st.markdown("---")
    
    st.markdown("### 🚀 Getting Started")
    
    st.markdown("""
    **Follow these simple steps:**
    
    1. **Get API Access** → Visit [console.groq.com](https://console.groq.com/) and create a free account
    2. **Update `app.py`** → Replace `GROQ_API_KEY` with your real key
    3. **Upload Document** → Add your PDF study material
    4. **Start Learning** → Choose notes, chat, or podcast!
    """)
    
    st.markdown("---")
    
    col_feat1, col_feat2, col_feat3 = st.columns(3)
    
    with col_feat1:
        st.markdown("""
        <div class="feature-card">
            <h3>📝 Smart Notes</h3>
            <p>Transform PDFs into beautifully organized study notes with key concepts highlighted and structured content.</p>
        </div>
        """, unsafe_allow_html=True)
    
    with col_feat2:
        st.markdown("""
        <div class="feature-card">
            <h3>💬 Interactive Chat</h3>
            <p>Ask questions and get instant, accurate answers based on your study material. Like having a personal tutor.</p>
        </div>
        """, unsafe_allow_html=True)
    
    with col_feat3:
        st.markdown("""
        <div class="feature-card">
            <h3>🎧 Audio Learning</h3>
            <p>Convert your notes into engaging podcasts. Study while commuting, exercising, or relaxing.</p>
        </div>
        """, unsafe_allow_html=True)
    
elif not uploaded_file and not youtube_url and not has_saved_audio:
    st.info("👈 Please upload a PDF, paste a YouTube URL, or record voice in the sidebar to continue")
    
    st.markdown("---")
    
    st.markdown("### ✨ Features")
    
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("""
        **📝 Study Notes**
        - Multiple formatting styles
        - Automatic organization
        - Key concept highlighting
        - Downloadable markdown files
        
        **💬 Chat Assistant**
        - Ask any question about your document
        - Get instant, accurate answers
        - Conversation history
        - Context-aware responses
        """)
    
    with col2:
        st.markdown("""
        **🎧 Audio Podcasts**
        - Convert text to speech
        - Multiple voice options
        - Adjustable length
        - Download as MP3
        
        **⚡ Performance**
        - Lightning-fast responses
        - Real-time generation
        - Session statistics
        - Speed metrics
        """)

elif (uploaded_file or youtube_url or has_saved_audio) and api_valid:
    if has_saved_audio:
        audio_bytes = st.session_state.saved_audio_bytes
        audio_hash = st.session_state.saved_audio_hash or (
            hashlib.md5(audio_bytes).hexdigest() if audio_bytes else "empty"
        )
        source_key = f"audio_{audio_hash}"
        if 'source_text' not in st.session_state or st.session_state.get('current_source_key') != source_key:
            with st.spinner("Transcribing voice recording..."):
                st.session_state.source_text = transcribe_audio_recording(
                    client,
                    audio_bytes,
                    st.session_state.saved_audio_name or "voice_recording.wav"
                )
                st.session_state.current_source_key = source_key
                st.session_state.current_file = f"voice_{audio_hash[:8]}"
        source_label = "Voice Recording"
    elif youtube_url:
        source_key = youtube_url.strip()
        if 'source_text' not in st.session_state or st.session_state.get('current_source_key') != source_key:
            with st.spinner("Fetching YouTube transcript..."):
                st.session_state.source_text = extract_youtube_transcript(source_key)
                st.session_state.current_source_key = source_key
                video_id = extract_youtube_video_id(source_key) or "youtube_video"
                st.session_state.current_file = f"youtube_{video_id}"
        source_label = "YouTube Transcript"
    else:
        source_key = uploaded_file.name
        if 'source_text' not in st.session_state or st.session_state.get('current_source_key') != source_key:
            with st.spinner("Reading document..."):
                st.session_state.source_text = extract_pdf_text(uploaded_file)
                st.session_state.current_source_key = source_key
                st.session_state.current_file = uploaded_file.name
        source_label = "PDF Document"
    raw_text = st.session_state.source_text
    
    if not raw_text:
        if has_saved_audio:
            st.error("Could not transcribe audio. Please retry with a clearer recording.")
        elif youtube_url:
            st.error("Could not extract text. This video may not have an available transcript.")
        else:
            st.error("Could not extract text. Please ensure the PDF contains readable text.")
        st.stop()
    
    # Document Stats
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        if uploaded_file and not youtube_url and not has_saved_audio:
            st.metric("Pages", len(PdfReader(uploaded_file).pages))
        else:
            transcript_segments = max(1, len(raw_text) // 1200)
            st.metric("Segments", transcript_segments)
    with col2:
        st.metric("📝 Words", f"{len(raw_text.split()):,}")
    with col3:
        st.metric("🔤 Characters", f"{len(raw_text):,}")
    with col4:
        reading_time = len(raw_text.split()) // 200
        st.metric("Read Time", f"{reading_time} min")

    st.caption(f"Source: {source_label}")
    st.markdown("---")
    
    # Tabs
    tab1, tab2, tab3, tab4 = st.tabs(["📝 Study Notes", "💬 Chat Assistant", "🎧 Audio Podcast", "✅ Quiz"])
    
    # --- TAB 1: STUDY NOTES ---
    with tab1:
        st.markdown("### Generate Study Notes")
        
        col_x, col_y = st.columns([2, 1])
        with col_x:
            st.info("Transform your document into organized, comprehensive study notes")
        with col_y:
            generate_btn = st.button(
                "Generate",
                use_container_width=True,
                key="gen_notes",
                disabled=ui_locked_for_recording,
            )
        
        if generate_btn:
            with st.spinner("Creating your study notes..."):
                start_time = time.time()
                
                style_map = {
                    "📘 Professional": "formal academic language with clear structure",
                    "📝 Concise": "brief, focusing only on key concepts",
                    "📖 Detailed": "comprehensive with examples and explanations",
                    "• Bullet Points": "organized bullet point format"
                }
                
                prompt = f"""Create well-organized study notes from this text.

Style: {style_map[note_style]}

Requirements:
- Use **bold** for key terms
- Use ## for main sections, ### for subsections
- Include tables for comparisons where helpful
- Add relevant emojis for visual organization
- End with a "Key Takeaways" section

Text:
{chunk_text(raw_text, 20000)}

Create the study notes:"""
                
                result = generate_with_retry(client, prompt, model_name)
                
                if result:
                    elapsed = time.time() - start_time
                    st.session_state['notes'] = result
                    st.session_state.stats['notes'] += 1
                    st.success(f"✅ Generated in {elapsed:.1f}s")
        
        # Display notes
        if 'notes' in st.session_state:
            st.markdown("---")
            st.markdown(st.session_state['notes'])
            notes_pdf = notes_to_pdf_bytes(st.session_state['notes'])
            
            st.download_button(
                "📥 Download Notes",
                data=notes_pdf,
                file_name=f"notes_{st.session_state.get('current_file', 'document')}.pdf",
                mime="application/pdf",
                use_container_width=False
            )
    
    # --- TAB 2: CHAT ---
    with tab2:
        st.markdown("### Ask Questions About Your Document")
        
        # Display chat
        for msg in st.session_state.chat_history:
            with st.chat_message(msg["role"]):
                st.write(msg["content"])
                if msg["role"] == "assistant" and "time" in msg:
                    st.caption(f"⚡ {msg['time']:.1f}s")
        
        # Chat input
        if user_query := st.chat_input("Type your question here...", disabled=ui_locked_for_recording):
            with st.chat_message("user"):
                st.write(user_query)
            
            with st.chat_message("assistant"):
                with st.spinner("Thinking..."):
                    start_time = time.time()
                    
                    prompt = f"""Answer this question based on the document content. Be clear and educational.

Document:
{chunk_text(raw_text, 15000)}

Question: {user_query}

Answer:"""
                    
                    result = generate_with_retry(client, prompt, model_name)
                    
                    if result:
                        elapsed = time.time() - start_time
                        st.write(result)
                        st.caption(f"⚡ {elapsed:.1f}s")
                        
                        st.session_state.chat_history.append({"role": "user", "content": user_query})
                        st.session_state.chat_history.append({"role": "assistant", "content": result, "time": elapsed})
                        st.session_state.stats['chats'] += 1
        
        # Clear button
        if st.session_state.chat_history:
            if st.button("Clear Conversation", disabled=ui_locked_for_recording):
                st.session_state.chat_history = []
                st.rerun()
    
    # --- TAB 3: PODCAST ---
    with tab3:
        st.markdown("### Create Audio Podcast")
        
        podcast_length = st.slider(
            "Duration (minutes)",
            min_value=1,
            max_value=5,
            value=2,
            help="Approximate podcast length",
            disabled=ui_locked_for_recording,
        )
        
        if st.button("Generate Podcast", use_container_width=True, key="gen_podcast", disabled=ui_locked_for_recording):
            with st.spinner("Creating podcast script..."):
                prompt = f"""Create an engaging {podcast_length}-minute podcast script.

Style: Conversational and informative
Include: Introduction, main content, conclusion
Use: Natural speech patterns, no special formatting

Content:
{chunk_text(raw_text, 5000)}

Script:"""
                
                script = generate_with_retry(client, prompt, model_name)
                
                if script:
                    st.success("✅ Script created!")
                    
                    with st.expander("📄 View Script"):
                        st.write(script)
                    
                    with st.spinner("🔊 Converting to audio..."):
                        try:
                            async def make_audio():
                                communicate = edge_tts.Communicate(script, voice_name)
                                await communicate.save("study_audio.mp3")
                            
                            asyncio.run(make_audio())
                            st.success("✅ Audio ready!")
                            st.audio("study_audio.mp3")
                            
                            with open("study_audio.mp3", "rb") as audio_file:
                                st.download_button(
                                    "📥 Download Podcast",
                                    data=audio_file,
                                    file_name=f"podcast_{st.session_state.get('current_file', 'study')}.mp3",
                                    mime="audio/mp3",
                                    use_container_width=False
                                )
                            
                            st.session_state.stats['podcasts'] += 1
                            
                        except Exception as e:
                            st.error(f"Audio generation failed: {str(e)}")

    # --- TAB 4: QUIZ ---
    with tab4:
        st.markdown("### Generate Quiz")
        st.info("Create multiple-choice questions from your study material.")

        quiz_count = st.number_input(
            "Number of questions",
            min_value=1,
            max_value=30,
            value=5,
            step=1,
            key="quiz_count",
            disabled=ui_locked_for_recording,
        )

        if st.button("Generate Quiz", use_container_width=True, key="gen_quiz", disabled=ui_locked_for_recording):
            with st.spinner("Generating quiz questions..."):
                quiz_prompt = f"""Generate exactly {quiz_count} multiple-choice questions based on the material below.

Rules:
- Return valid JSON only
- Output must be an array
- Each item must contain:
  - question (string)
  - options (array of exactly 4 strings)
  - answer (string, must exactly match one option)
  - explanation (string, short)
- Cover important concepts and avoid trivial wording

Material:
{chunk_text(raw_text, 14000)}
"""

                quiz_raw = generate_with_retry(client, quiz_prompt, model_name)
                quiz_items = None

                if quiz_raw:
                    try:
                        quiz_items = json.loads(quiz_raw)
                    except Exception:
                        start_idx = quiz_raw.find("[")
                        end_idx = quiz_raw.rfind("]")
                        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
                            try:
                                quiz_items = json.loads(quiz_raw[start_idx:end_idx + 1])
                            except Exception:
                                quiz_items = None

                if not isinstance(quiz_items, list) or not quiz_items:
                    st.error("Could not parse quiz output. Please try again.")
                else:
                    valid_items = []
                    for item in quiz_items:
                        question = str(item.get("question", "")).strip()
                        options = item.get("options", [])
                        answer = str(item.get("answer", "")).strip()
                        explanation = str(item.get("explanation", "")).strip()
                        if not question or not isinstance(options, list) or len(options) != 4:
                            continue
                        clean_options = [str(opt).strip() for opt in options if str(opt).strip()]
                        if len(clean_options) != 4:
                            continue
                        if answer not in clean_options:
                            continue
                        valid_items.append(
                            {
                                "question": question,
                                "options": clean_options,
                                "answer": answer,
                                "explanation": explanation,
                            }
                        )

                    if not valid_items:
                        st.error("Quiz was generated but had invalid structure. Please try again.")
                    else:
                        st.session_state.quiz_items = valid_items[:quiz_count]
                        st.session_state.quiz_source_key = st.session_state.get("current_source_key", "")
                        st.session_state.stats['quizzes'] += 1
                        st.success(f"Generated {len(st.session_state.quiz_items)} questions.")

        if (
            "quiz_items" in st.session_state
            and st.session_state.get("quiz_source_key") == st.session_state.get("current_source_key")
        ):
            st.markdown("---")
            st.markdown("### Take Quiz")

            for idx, item in enumerate(st.session_state.quiz_items, start=1):
                st.markdown(f"**Q{idx}. {item['question']}**")
                st.radio(
                    "Select one answer:",
                    item["options"],
                    key=f"quiz_answer_{idx}",
                    index=None,
                )

            if st.button("Submit Quiz", key="submit_quiz", use_container_width=True, disabled=ui_locked_for_recording):
                score = 0
                total = len(st.session_state.quiz_items)
                st.markdown("---")
                st.markdown("### Quiz Result")

                for idx, item in enumerate(st.session_state.quiz_items, start=1):
                    selected = st.session_state.get(f"quiz_answer_{idx}")
                    correct = item["answer"]
                    if selected == correct:
                        score += 1
                        st.success(f"Q{idx}: Correct")
                    else:
                        st.error(f"Q{idx}: Incorrect. Correct answer: {correct}")
                    if item.get("explanation"):
                        st.caption(f"Explanation: {item['explanation']}")

                st.info(f"Score: {score}/{total}")

# Footer
st.markdown("---")
st.markdown("""
<div style='text-align: center; color: #9ca3af; font-size: 0.85rem;'>
    <p>Made with ❤️ for students everywhere | Student companion AI © 2026</p>
</div>
""", unsafe_allow_html=True)


