# Chatbot-Scraper
# URI eCampus Scraper

This project is a Python-based scraper designed to collect and organize URI eCampus and course-related information.

## Features

- Scrapes eCampus course information
- Supports automated scraping workflows
- Organizes scraped data into models and structured outputs
- Includes Docker support for easier deployment
- Modular scraper and model architecture

## Project Structure

```text
scraper/        -> scraping logic and API interaction
models/         -> data models and shared structures
run.py          -> main execution script
autorun.py      -> automation runner
fetch.py        -> fetch helper utilities
docker-compose.yml -> Docker setup
Dockerfile      -> container configuration
