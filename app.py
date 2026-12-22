import re
import streamlit as st


STOP_WORDS = {
    "about", "after", "again", "also", "and", "are", "because", "been",
    "before", "being", "but", "can", "could", "for", "from", "have", "into",
    "its", "more", "most", "not", "our", "out", "over", "such", "than",
    "that", "the", "their", "them", "then", "there", "these", "they", "this",
    "those", "through", "under", "use", "was", "were", "what", "when",
    "where", "which", "while", "with", "will", "within", "you", "your",
}


def extract_keywords(text):
    words = re.findall(r"[a-zA-Z][a-zA-Z+#.-]{1,}", text.lower())
    keywords = {word.strip(".-") for word in words}
    return {word for word in keywords if word and word not in STOP_WORDS}


def score_match(resume, job_description):
    job_keywords = extract_keywords(job_description)
    if not job_keywords:
        return 0, set(), set()

    resume_keywords = extract_keywords(resume)
    matched = job_keywords & resume_keywords
    missing = job_keywords - resume_keywords
    score = round(len(matched) / len(job_keywords) * 100)
    return score, matched, missing


st.set_page_config(page_title="JobFit Agent")
st.title("JobFit Agent")
st.caption("A simple, private-by-default resume and job description matcher.")

resume = st.text_area(
    "Paste your resume",
    height=220,
    placeholder="Add your resume text here...",
)
job_description = st.text_area(
    "Paste a job description",
    height=220,
    placeholder="Add the role description here...",
)

if st.button("Analyze match", type="primary"):
    if not resume.strip() or not job_description.strip():
        st.warning("Paste both your resume and a job description to get a match.")
    else:
        score, matched, missing = score_match(resume, job_description)
        st.subheader("Keyword match")
        st.metric("Role keyword coverage", f"{score}%")
        st.caption(
            "This is a basic keyword overlap estimate, not a hiring prediction."
        )

        left, right = st.columns(2)
        with left:
            st.markdown("**Keywords found in your resume**")
            st.write(", ".join(sorted(matched)) if matched else "No overlapping keywords found.")
        with right:
            st.markdown("**Keywords to consider addressing**")
            st.write(", ".join(sorted(missing)) if missing else "All detected role keywords were found.")
