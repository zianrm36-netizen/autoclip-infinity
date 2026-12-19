
import requests

PROVIDERS = {
    "github": "https://api.github.com",
    "huggingface": "https://huggingface.co",
    "google_colab": "https://colab.research.google.com",
}

def scan():
    print("\n=== AUTOCLIP PROVIDER SCANNER ===")

    for name, url in PROVIDERS.items():
        try:
            response = requests.get(url, timeout=15)
            if response.status_code < 400:
                print(f"[ONLINE] {name}: HTTP {response.status_code}")
            else:
                print(f"[LIMITED] {name}: HTTP {response.status_code}")
        except requests.RequestException as error:
            print(f"[OFFLINE] {name}: {error}")

if __name__ == "__main__":
    scan()
