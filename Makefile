IMAGE := uptime-cli
REGISTRY := gitlab.homelab.com:5050/peterk/uptime-cli

.PHONY: build run push clean

build:
	docker build -t $(IMAGE) .

run: build
	@test -n "$(UPTIME_API_KEY)" || (echo "Error: UPTIME_API_KEY is not set" && exit 1)
	docker run --rm -e UPTIME_API_KEY=$(UPTIME_API_KEY) $(IMAGE) $(ARGS)

push: build
	docker tag $(IMAGE) $(REGISTRY):latest
	docker push $(REGISTRY):latest

clean:
	docker rmi $(IMAGE) $(REGISTRY):latest 2>/dev/null || true
