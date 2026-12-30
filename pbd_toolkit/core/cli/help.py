"""Translate Typer's help metadata at invocation time, including built-in labels."""

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

import typer
from typer.core import TyperArgument, TyperGroup

from pbd_toolkit.core import i18n

try:
    from typer._click import exceptions as click_errors
except ImportError:  # Older Typer versions use standalone Click.
    if not TYPE_CHECKING:
        from click import exceptions as click_errors


class LocalizedContext(typer.Context):
    """Render German help without changing shared command or Rich objects."""

    def get_help(self) -> str:
        if i18n.resolve_language() == i18n.DEFAULT_LANGUAGE:
            return super().get_help()

        translate_func = i18n.get_translator()
        command = self.command
        formatter = self.make_formatter()
        usage = " ".join(command.collect_usage_pieces(self))
        usage = usage.replace("[OPTIONS]", translate_func("[OPTIONS]")).replace(
            "COMMAND [ARGS]...", translate_func("COMMAND [ARGS]...")
        )
        formatter.write_usage(
            self.command_path, usage, prefix=translate_func("Usage: ")
        )
        if command.help:
            formatter.write_paragraph()
            # Our command docstrings use Rich bold markup around example headings.
            text = translate_func(command.help)
            formatter.write_text(text.replace("[bold]", "").replace("[/bold]", ""))

        arguments: list[tuple[str, str]] = []
        options: list[tuple[str, str]] = []
        for param in command.get_params(self):
            record = param.get_help_record(self)
            if record is None:
                continue
            flags, description = record
            source = getattr(param, "help", None) or ""
            if param is command.get_help_option(self):
                label = translate_func("Show this message and exit.")
            else:
                label = translate_func(source) if source else ""
            # Keep Click's actual defaults and required markers, including false and zero.
            extra = description.removeprefix(source)
            extra = extra.replace("[default: ", translate_func("[default: ")).replace(
                "[required]", translate_func("[required]")
            )
            rows = arguments if isinstance(param, TyperArgument) else options
            rows.append((flags, label + extra))

        for title, entries in (
            (translate_func("Arguments"), arguments),
            (translate_func("Options"), options),
        ):
            if entries:
                with formatter.section(title):
                    formatter.write_dl(entries)
        if isinstance(command, TyperGroup):
            with formatter.section(translate_func("Commands")):
                formatter.write_dl(
                    [
                        (name, translate_func(child.help).split("\n\n")[0])
                        for name, child in command.commands.items()
                        if not child.hidden and child.help
                    ]
                )
        return formatter.getvalue().rstrip()


def _usage_error(
    exc: click_errors.UsageError, translate_func: Callable[[str], str]
) -> str:
    """Keep the original option identifiers and avoid echoing invalid secret values."""
    if isinstance(exc, click_errors.NoSuchOption):
        message = translate_func("Unknown option: {}").format(exc.option_name)
        if exc.possibilities:
            message += " " + translate_func("Possible options: {}").format(
                ", ".join(sorted(exc.possibilities))
            )
        return message
    if isinstance(exc, click_errors.BadOptionUsage):
        return translate_func("Invalid use of option {}.").format(exc.option_name)
    if isinstance(exc, typer.BadParameter) and exc.param:
        name = " / ".join(exc.param.opts) or exc.param.name
        if isinstance(exc, click_errors.MissingParameter):
            return translate_func("Missing parameter: {}").format(name)
        return translate_func("Invalid value for {}.").format(name)
    return translate_func("Unknown command or invalid arguments.")


class LocalizedGroup(TyperGroup):
    """Use one help context for the root and all Typer commands."""

    context_class = LocalizedContext

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        for command in self.commands.values():
            command.context_class = LocalizedContext

    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        windows_expand_args: bool = True,
        **kwargs: Any,
    ) -> Any:
        if not standalone_mode or i18n.resolve_language() == i18n.DEFAULT_LANGUAGE:
            return super().main(
                args,
                prog_name,
                complete_var,
                standalone_mode,
                windows_expand_args,
                **kwargs,
            )

        # Let Click return its original exit code and intercept parsing failures
        # before Typer renders its English error panel.
        try:
            code = super().main(
                args, prog_name, complete_var, False, windows_expand_args, **kwargs
            )
        except click_errors.NoArgsIsHelpError as exc:
            typer.echo(exc.format_message(), err=True)
            code = exc.exit_code
        except click_errors.UsageError as exc:
            translate_func = i18n.get_translator()
            typer.echo(
                translate_func("Error: {}").format(_usage_error(exc, translate_func)),
                err=True,
            )
            if exc.ctx:
                typer.echo(
                    translate_func("For help, run {} --help.").format(
                        exc.ctx.command_path
                    ),
                    err=True,
                )
            code = exc.exit_code
        except typer.Abort:
            translate_func = i18n.get_translator()
            typer.echo(translate_func("Aborted."), err=True)
            code = 1
        raise SystemExit(code)
