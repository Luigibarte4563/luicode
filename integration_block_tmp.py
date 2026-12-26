    async def admin_config(self) -> JsonObject:
        return await self._configuration.admin_config()

    async def admin_values(self) -> ValueState:
        return await self._configuration.admin_values()

    async def claude_vscode_status(self) -> JsonObject:
        return await self._claude_vscode("status")

    async def connect_claude_vscode(self) -> JsonObject:
        return await self._claude_vscode("connect")

    async def disconnect_claude_vscode(self) -> JsonObject:
        return await self._claude_vscode("disconnect")

    def _check_integration_available(self) -> None:
        if self._draining or self._pending_fields:
            raise ApplicationUnavailableError(
                "Wait for LUICODE to restart before changing the integration."
            )

    async def _run_integration(
        self,
        operations: IntegrationOperations,
        action: IntegrationAction,
        update: IntegrationUpdate,
    ) -> JsonObject:
        """Run one integration action: config lock, worker hop, shared bookkeeping."""

        async with self._config_lock:
            self._check_integration_available()
            settings = self.settings
            try:
                result = await operations.operate(action, settings, update)
            except ApplicationError:
                raise
            except Exception as error:
                response = operations.translate(error)
                if response is None:
                    raise
                raise response from None
            if action in {"connect", "disconnect"}:
                update.complete()
            if action == "status":
                if operations.finalize_status is not None:
                    operations.finalize_status(result, update)
                result["update"] = update.snapshot()
            return result

    def _start_integration_update(
        self,
        update: IntegrationUpdate,
        operation: Callable[[], Awaitable[JsonObject]],
    ) -> JsonObject:
        self._check_integration_available()
        if update.task is None or update.task.done():
            update.state, update.changed, update.message = "starting", False, None

            async def run() -> None:
                try:
                    result = await operation()
                    update.complete(result.get("changed") is True)
                except ApplicationError as exc:
                    update.state, update.message = "failed", exc.message
                except Exception as exc:
                    update.state = "failed"
                    update.message = (
                        "Could not update integration settings. Retry shortly."
                    )
                    logger.warning(
                        "Integration update failed: exc_type={}", type(exc).__name__
                    )

            update.task = asyncio.create_task(run(), name="luicode-integration-update")
            self._startup_tasks.append(update.task)
            update.task.add_done_callback(self._startup_tasks.remove)
        return {"update": update.snapshot()}

    async def refresh_claude_vscode(self) -> JsonObject:
        return self._start_integration_update(
            self._claude_update, partial(self._claude_vscode, "refresh")
        )

    async def refresh_codex_integration(self) -> JsonObject:
        return self._start_integration_update(
            self._codex_update, partial(self._codex_integration, "refresh")
        )

    async def jetbrains_acp_status(self) -> JsonObject:
        return await self._jetbrains_acp("status")

    async def connect_jetbrains_acp(self) -> JsonObject:
        return await self._jetbrains_acp("connect")

    async def disconnect_jetbrains_acp(self) -> JsonObject:
        return await self._jetbrains_acp("disconnect")

    async def refresh_jetbrains_acp(self) -> JsonObject:
        return self._start_integration_update(
            self._jetbrains_update, partial(self._jetbrains_acp, "refresh")
        )

    async def _jetbrains_acp(self, action: IntegrationAction) -> JsonObject:
        return await self._run_integration(
            JETBRAINS_OPERATIONS, action, self._jetbrains_update
        )

    async def claude_desktop_status(self) -> JsonObject:
        return await self._claude_desktop("status")

    async def connect_claude_desktop(self) -> JsonObject:
        return await self._claude_desktop("connect")

    async def disconnect_claude_desktop(self) -> JsonObject:
        return await self._claude_desktop("disconnect")

    async def refresh_claude_desktop(self) -> JsonObject:
        return self._start_integration_update(
            self._desktop_update, partial(self._claude_desktop, "refresh")
        )

    async def _claude_desktop(self, action: IntegrationAction) -> JsonObject:
        return await self._run_integration(
            DESKTOP_OPERATIONS, action, self._desktop_update
        )

    async def _claude_vscode(self, action: IntegrationAction) -> JsonObject:
        return await self._run_integration(
            VSCODE_OPERATIONS, action, self._claude_update
        )

    async def codex_integration_status(self) -> JsonObject:
        return await self._codex_integration("status")

    async def connect_codex(self) -> JsonObject:
        return await self._codex_integration("connect")

    async def disconnect_codex(self) -> JsonObject:
        return await self._codex_integration("disconnect")

    async def _codex_integration(self, action: IntegrationAction) -> JsonObject:
        wait = InitializationWait(None) if action == "refresh" else InitializationWait()
        needs_catalog = action in {"connect", "refresh"}
        try:
            if action == "refresh":
                async with self._config_lock:
                    self._check_integration_available()
                    url = local_proxy_root_url(self.settings)
                    if not await run_sync_owned(
                        lambda: codex_integration.recognizes_connection(
                            codex_integration.config_path(), url
                        )
                    ):
                        return {"changed": False}
            while True:
                generation_id = (
                    await self.provider_manager.wait_for_catalog_file(wait)
                    if needs_catalog
                    else None
                )
                async with self._config_lock:
                    self._check_integration_available()
                    if needs_catalog and (
                        generation_id != self.provider_manager.current_generation_id
                        or self.provider_manager.catalog_status()["catalog"] != "ready"
                    ):
                        continue
                    url = local_proxy_root_url(self.settings)

                    def operate(url: str = url) -> JsonObject:
                        path = codex_integration.config_path()
                        if action == "status" and self._codex_update.state != "ready":
                            return {
                                "connected": None,
                                "paths": {"codex_config": str(path.resolve())},
                            }
                        if action == "refresh":
                            return {
                                "changed": codex_integration.refresh_connected(
                                    path, codex_model_catalog_path(), url
                                )
                            }
                        return codex_integration.configure(
                            path,
                            codex_model_catalog_path(),
                            url,
                            None if action == "status" else action == "connect",
                        )

                    result = await run_sync_owned(operate)
                    if action in {"connect", "disconnect"}:
                        self._codex_update.complete()
                    if action == "status":
                        result["update"] = self._codex_update.snapshot()
                    return result
        except ValueError, UnicodeError:
            raise InvalidRequestError(
                "Could not read Codex settings. Check the TOML in config.toml."
            ) from None
        except OSError:
            raise ApplicationUnavailableError(
                "Could not access Codex config.toml. Check file permissions and try again."
            ) from None
