import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI()

response = client.responses.create(
    model=os.environ["OPENAI_MODEL"],
    instructions="You are a personal budgeting assistant.",
    input="Categorize this purchase: $15.50 for lunch",
    store=False
)

print(response.output_text)