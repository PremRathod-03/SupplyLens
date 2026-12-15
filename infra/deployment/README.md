# Deployment preparation

Build images from `backend` and `frontend` with Docker. The existing checks workflow runs backend and frontend checks; add image builds to validate packaging.

`infra/bicep/main.bicep` describes private Azure Container Apps in an existing managed environment. It requires separately managed PostgreSQL with pgvector, Neo4j, private networking, a registry accessible to the environment, and distinct role secrets. Supply parameters through a protected deployment mechanism. The API has no public ingress. The template does not provision databases, registry or networking. Configure analytics credentials and optional Groq Free secrets separately before enabling retrieval or generation. Use TLS and a private authenticated access gateway for operators.

Validate Bicep with `az bicep build --file infra/bicep/main.bicep`. Build and push images to your approved registry, then use `az deployment group what-if` with protected parameters before any authorized deployment. Run migrations and seed or restore approved data from a controlled job before traffic. Roll back by routing to the previous Container Apps revision and restoring compatible database backups if migrations require it. Keep secrets in a managed secret store and rotate them independently. No cloud deployment has been performed.
