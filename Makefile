export DATA_PATH ?= /home/kishino/data
COMPOSE = docker compose -f srcs/docker-compose.yml

.PHONY: all up down clean fclean re logs ps dirs secrets preflight smoke

all: up

# Build and start the mandatory stack.
up re: dirs secrets
	$(COMPOSE) up -d --build --wait --wait-timeout 240 $(if $(filter re,$@),--force-recreate)

# Probe only the VM loopback listener, with no redirects or proxy.
smoke:
	@code=$$(curl --noproxy '*' --resolve kishino.42.fr:443:127.0.0.1 \
		-ksS --max-time 10 -o /dev/null -w '%{http_code}' https://kishino.42.fr/wp-login.php) && \
		test "$$code" = 200 || { echo "WordPress login is not ready" >&2; exit 1; }
	@echo "WordPress login returned HTTP 200"

# Stop containers while preserving images and data.
down:
	$(COMPOSE) down

# Remove locally built images while preserving persistent data.
clean:
	$(COMPOSE) down --rmi all

# Compatibility target. Never delete named volumes or host data.
fclean: clean

# Follow logs from every service.
logs:
	$(COMPOSE) logs -f

# Show the current Compose service state.
ps:
	$(COMPOSE) ps

# Check the same path Compose will mount before creating directories.
preflight:
	@set -e; \
	test -n "$$DATA_PATH" || { echo "DATA_PATH must not be empty" >&2; exit 1; }; \
	case "$$DATA_PATH/" in \
		*//*|*/../*|*/./*) echo "Invalid DATA_PATH" >&2; exit 1 ;; \
		/*) ;; \
		*) echo "DATA_PATH must be absolute" >&2; exit 1 ;; \
	esac; \
	for dir in "$$DATA_PATH" "$$DATA_PATH/wordpress" "$$DATA_PATH/mariadb"; do \
		if [ -L "$$dir" ] || { [ -e "$$dir" ] && [ ! -d "$$dir" ]; }; then \
			echo "Expected a real directory: $$dir" >&2; exit 1; \
		fi; \
	done
	$(COMPOSE) config --quiet

dirs: preflight
	@mkdir -p "$$DATA_PATH/wordpress" "$$DATA_PATH/mariadb"

# Only a fresh install may provision a new identity for the stored data.
secrets: preflight
	@set -e; umask 077; \
	for dir in "$$DATA_PATH/mariadb" "$$DATA_PATH/wordpress"; do \
		if [ -d "$$dir" ]; then \
			if ! entry=$$(find "$$dir" -mindepth 1 -maxdepth 1 -print -quit) || [ -n "$$entry" ]; then \
				echo "Keeping existing site configuration. Restore the matching files before starting." >&2; \
				exit 0; \
			fi; \
		fi; \
	done; \
	mkdir -p secrets; \
	if [ ! -f secrets/db_root_password.txt ]; then \
		value=$$(openssl rand -hex 16); \
		printf '%s' "$$value" > secrets/db_root_password.txt; \
	fi; \
	chmod 600 secrets/db_root_password.txt; \
	if [ ! -f secrets/db_password.txt ]; then \
		value=$$(openssl rand -hex 16); \
		printf '%s' "$$value" > secrets/db_password.txt; \
	fi; \
	chmod 600 secrets/db_password.txt; \
	if [ ! -f secrets/credentials.txt ]; then \
		wp_admin_password=$$(openssl rand -hex 16); \
		wp_user_password=$$(openssl rand -hex 16); \
		printf '%s\n' \
			"WP_ADMIN_PASSWORD=$$wp_admin_password" \
			"WP_USER_PASSWORD=$$wp_user_password" > secrets/credentials.txt; \
	fi; \
	chmod 600 secrets/credentials.txt
