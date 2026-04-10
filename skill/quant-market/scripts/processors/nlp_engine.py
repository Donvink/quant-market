from transformers import AutoTokenizer, AutoModelForSequenceClassification
import torch
import spacy
from typing import List, Dict, Tuple

from ..core.config import config


class NLPEngine:
    def __init__(self):
        model_name = config.nlp.sentiment_model
        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModelForSequenceClassification.from_pretrained(model_name)
        self.nlp = spacy.load("en_core_web_sm")
        self.threshold_pos = config.nlp.sentiment_threshold_positive
        self.threshold_neg = config.nlp.sentiment_threshold_negative

    def analyze_sentiment(self, text: str) -> Dict[str, float]:
        inputs = self.tokenizer(text, return_tensors="pt", truncation=True, max_length=512)
        with torch.no_grad():
            outputs = self.model(**inputs)
        scores = torch.softmax(outputs.logits, dim=1).squeeze().tolist()
        # FinBERT 输出顺序: [positive, negative, neutral]
        label = "neutral"
        if scores[0] > scores[1] and scores[0] > self.threshold_pos:
            label = "positive"
        elif scores[1] > scores[0] and scores[1] > self.threshold_neg:
            label = "negative"

        return {
            "positive": scores[0],
            "negative": scores[1],
            "neutral": scores[2],
            "label": label,
            "score": scores[0] - scores[1]  # 复合分数
        }

    def extract_entities(self, text: str) -> List[Dict[str, str]]:
        doc = self.nlp(text)
        entities = []
        for ent in doc.ents:
            if ent.label_ in ["ORG", "PERSON", "MONEY", "PERCENT"]:
                entities.append({"text": ent.text, "label": ent.label_})
        return entities