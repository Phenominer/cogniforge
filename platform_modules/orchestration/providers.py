"""Model protocol adapters with a fixed origin taken from an approved inventory."""
import json
import httpx


class ChatCompletions:
    def endpoint(self, inventory):
        if not inventory.endswith("/models"):
            raise ValueError("A compatible inventory URL ending in /models is required.")
        return inventory[:-len("models")] + "chat/completions"

    def generate(self, url, token, payload):
        with httpx.stream("POST",url,headers={"Authorization":"Bearer "+token},json=payload,
                          trust_env=False,follow_redirects=False,timeout=40) as response:
            response.raise_for_status()
            buf = bytearray()
            for chunk in response.iter_bytes():
                buf.extend(chunk)
                if len(buf)>500000:
                    raise ValueError("Provider response too large.")
        result = json.loads(buf)
        if token in json.dumps(result,ensure_ascii=False):
            raise ValueError("Unexpected response.")
        return result["choices"][0]["message"]["content"], result.get("usage",{})


ADAPTERS = {"Chat completions":ChatCompletions()}
