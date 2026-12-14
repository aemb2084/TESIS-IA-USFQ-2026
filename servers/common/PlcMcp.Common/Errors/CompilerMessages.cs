using System.Text.RegularExpressions;
using PlcMcp.Common.Contract;

namespace PlcMcp.Common.Errors;

/// <summary>One recognised message: the stable part of its text, its kind and the text for the engineer.</summary>
internal sealed class MessagePattern
{
    public MessagePattern(string stablePart, string kind, string message)
    {
        StablePart = stablePart;
        Kind = kind;
        Message = message;
    }

    public string StablePart { get; }

    public string Kind { get; }

    public string Message { get; }

    public static PlcError Translate(
        IEnumerable<MessagePattern> patterns, string platform, string original, PlcErrorLocation location)
    {
        var known = patterns.FirstOrDefault(
            pattern => original.IndexOf(pattern.StablePart, StringComparison.OrdinalIgnoreCase) >= 0);
        return new PlcError
        {
            Platform = platform,
            Location = location,
            Kind = known?.Kind ?? PlcErrorKind.Other,
            // A message no pattern knows is never discarded: it goes out as "other" with its text.
            Message = known?.Message ?? Messages.UnknownCompilerMessage(platform),
            OriginalMessage = original,
        };
    }
}

/// <summary>
/// Translates the compiler messages of TIA Portal V20 to the common error format. The stable
/// parts come from this project's own runs (TESIS-IA, evidence 0047).
/// Openness gives the path of a message empty on most leaves, so it is only a location hint.
/// </summary>
public static class TiaMessageTranslator
{
    private static readonly MessagePattern[] Patterns =
    {
        new("password for full access", PlcErrorKind.Protection, Messages.TiaFullAccessPassword),
        new("Password for confidential PLC configuration data is not configured", PlcErrorKind.Protection, Messages.TiaConfidentialPassword),
        new("communication certificate cannot be configured", PlcErrorKind.Protection, Messages.TiaCertificate),
        new("runtime right: Full access", PlcErrorKind.Protection, Messages.TiaFullAccessUser),
        new("does not contain any password protection", PlcErrorKind.Protection, Messages.TiaDisplayPassword),
        new("does not contain a configured protection level", PlcErrorKind.Protection, Messages.TiaNoProtectionLevel),
        new("There is a gap in the rack", PlcErrorKind.Hardware, Messages.TiaRackGap),
    };

    public static PlcError Translate(string description, string path = "") =>
        MessagePattern.Translate(
            Patterns,
            Platforms.Tia,
            description ?? "",
            new PlcErrorLocation { Block = string.IsNullOrWhiteSpace(path) ? null : path });

    private static readonly Regex BlockPath = new(@"^(.+) \((?:OB|FB|FC|DB)\d+\)$");
    private static readonly Regex NetworkPath = new(@"^Network (\d+)$");
    private static readonly Regex UndefinedTag = new(@"^Tag #?(.+?) not defined\.?$");
    private const string ProgramBlocks = "Program blocks";

    /// <summary>
    /// Translates a message with the paths of its parents in the message tree, root first.
    /// Measured: for an error of the program the
    /// tree is PLC › "Program blocks" › "Motor_FB (FB1)" › "Network 2", so the block and the
    /// network come from there. Any error inside a block is a syntax error for the correction loop.
    /// </summary>
    public static PlcError Translate(string description, string path, IReadOnlyList<string> parents)
    {
        var chain = parents.Concat(new[] { path ?? "" }).ToList();
        if (!chain.Contains(ProgramBlocks))
        {
            var hardware = Translate(description, "");
            hardware.Location = new PlcErrorLocation();
            return hardware;
        }
        var location = new PlcErrorLocation();
        foreach (var step in chain)
        {
            var block = BlockPath.Match(step);
            if (block.Success)
            {
                location.Block = block.Groups[1].Value;
            }
            var network = NetworkPath.Match(step);
            if (network.Success)
            {
                location.Network = int.Parse(network.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture);
            }
        }
        var text = description ?? "";
        var tag = UndefinedTag.Match(text);
        return new PlcError
        {
            Platform = Platforms.Tia,
            Location = location,
            Kind = PlcErrorKind.Syntax,
            Message = tag.Success ? Messages.TiaTagNotDefined(tag.Groups[1].Value) : Messages.TiaBlockError,
            OriginalMessage = text,
        };
    }
}

/// <summary>
/// Translates the messages of the Logix Designer SDK to the common error format. Studio 5000
/// reports one error per build, with a mnemonic and no location (TESIS-IA,
/// evidence 0004 and 0043).
/// </summary>
public static class LogixMessageTranslator
{
    private static readonly MessagePattern[] Patterns =
    {
        new("RxTAG_ALIAS_TARGET_NOT_FOUND", PlcErrorKind.Hardware, Messages.LogixAliasTarget),
        new("RxIOCsE_PROFILE_NOT_FOUND", PlcErrorKind.Hardware, Messages.LogixModuleProfile),

        // Program errors measured in TESIS-TASK-C5-FACTIBILIDAD and -TRADUCTORES; none has a location.
        new("RxCMP_E_OPERAND_TAGNOTFOUND", PlcErrorKind.Syntax, Messages.LogixTagNotFound),
        new("RxCMP_E_AUDIT_OUTPUTS", PlcErrorKind.Syntax, Messages.LogixNotOutput),
        new("RxCMP_E_AUDIT_INVALIDOPTYPE", PlcErrorKind.Syntax, Messages.LogixInvalidType),
    };

    private static readonly Regex LocalPath = new(
        @"\s*\(?[A-Za-z]:\\[^:*?""<>|\r\n()]*\.(?:ACD|L5X)\)?", RegexOptions.IgnoreCase);

    public static PlcError Translate(string originalMessage) =>
        MessagePattern.Translate(
            Patterns,
            Platforms.Logix,
            LocalPath.Replace(originalMessage ?? "", "").Trim(),
            new PlcErrorLocation());
}
