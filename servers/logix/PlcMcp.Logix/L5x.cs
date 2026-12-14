using System.Globalization;
using System.Security;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml.Linq;
using PlcMcp.Common.Contract;

namespace PlcMcp.Logix;

/// <summary>
/// What Studio 5000 needs to accept a module besides its catalog number: identity, revision and
/// the connection structure. It is read at run time from the sample projects Studio 5000
/// installs, which are Rockwell's and never enter the repository.
/// </summary>
public sealed record ModuleTemplate
{
    public required string Catalog { get; init; }

    public required int Vendor { get; init; }

    public required int ProductType { get; init; }

    public required int ProductCode { get; init; }

    public required int Major { get; init; }

    public required int Minor { get; init; }

    /// <summary>The <c>&lt;Communications&gt;</c> element of the sample, verbatim.</summary>
    public required string CommunicationsXml { get; init; }

    /// <summary>Names of the members of the input structure of the module.</summary>
    public required IReadOnlyList<string> InputMembers { get; init; }

    /// <summary>Names of the members of the output structure of the module.</summary>
    public required IReadOnlyList<string> OutputMembers { get; init; }
}

/// <summary>Reads <see cref="ModuleTemplate"/>s from L5X text.</summary>
public static partial class ModuleTemplateReader
{
    /// <summary>
    /// The modules of an L5X file that carry a complete connection structure (an input or an
    /// output tag), by catalog number. The first one of each catalog number wins.
    /// </summary>
    public static IReadOnlyDictionary<string, ModuleTemplate> Parse(string l5x)
    {
        var found = new Dictionary<string, ModuleTemplate>(StringComparer.Ordinal);
        AddFrom(l5x, found);
        return found;
    }

    /// <summary>Every template of the <c>.L5X</c> files of a folder; none when the folder is missing.</summary>
    public static IReadOnlyDictionary<string, ModuleTemplate> FromFolder(string folder)
    {
        var found = new Dictionary<string, ModuleTemplate>(StringComparer.Ordinal);
        if (!Directory.Exists(folder))
        {
            return found;
        }
        var files = Directory.EnumerateFiles(folder)
            .Where(file => file.EndsWith(".L5X", StringComparison.OrdinalIgnoreCase))
            .OrderBy(file => file, StringComparer.Ordinal);
        foreach (var file in files)
        {
            try
            {
                AddFrom(File.ReadAllText(file), found);
            }
            catch (IOException)
            {
                // A sample that cannot be read is skipped; the others still give templates.
            }
        }
        return found;
    }

    private static void AddFrom(string l5x, Dictionary<string, ModuleTemplate> found)
    {
        foreach (Match match in ModulePattern().Matches(l5x))
        {
            var catalog = match.Groups[1].Value;
            var body = match.Groups[2].Value;
            if (found.ContainsKey(catalog) || !(body.Contains("<InputTag") || body.Contains("<OutputTag")))
            {
                continue;
            }
            var start = body.IndexOf("<Communications", StringComparison.Ordinal);
            var end = body.IndexOf("</Communications>", StringComparison.Ordinal);
            if (start < 0 || end < 0)
            {
                continue;
            }
            var head = match.Value[..(match.Value.IndexOf('>') + 1)];
            var communications = body[start..(end + "</Communications>".Length)];
            if (Number(head, "Vendor") is not { } vendor
                || Number(head, "ProductType") is not { } productType
                || Number(head, "ProductCode") is not { } productCode
                || Number(head, "Major") is not { } major
                || Number(head, "Minor") is not { } minor)
            {
                continue;
            }
            found[catalog] = new ModuleTemplate
            {
                Catalog = catalog,
                Vendor = vendor,
                ProductType = productType,
                ProductCode = productCode,
                Major = major,
                Minor = minor,
                CommunicationsXml = communications,
                InputMembers = Members(communications, "InputTag"),
                OutputMembers = Members(communications, "OutputTag"),
            };
        }
    }

    private static List<string> Members(string communications, string tag)
    {
        var block = Regex.Match(communications, $"<{tag}[^>]*>(.*?)</{tag}>", RegexOptions.Singleline);
        return block.Success
            ? MemberPattern().Matches(block.Value).Select(member => member.Groups[1].Value).ToList()
            : [];
    }

    private static int? Number(string element, string attribute)
    {
        var match = Regex.Match(element, $"\\b{attribute}=\"(\\d+)\"");
        return match.Success ? int.Parse(match.Groups[1].Value, CultureInfo.InvariantCulture) : null;
    }

    [GeneratedRegex("<Module [^>]*CatalogNumber=\"([^\"]+)\"[^>]*>(.*?)</Module>", RegexOptions.Singleline)]
    private static partial Regex ModulePattern();

    [GeneratedRegex("<DataValueMember Name=\"([^\"]+)\"")]
    private static partial Regex MemberPattern();
}

/// <summary>The alias target of a tag on a channel of a module in the local chassis.</summary>
public static class AliasForms
{
    /// <summary>
    /// Derived from the structure of the template (TESIS-IA, evidence 0043, FC-0043-06): a member
    /// <c>Data</c> gives one bit per channel, <c>Local:&lt;slot&gt;:I.Data.&lt;n&gt;</c>; members
    /// <c>Ch0Data</c>, <c>Ch1Data</c>… give <c>Local:&lt;slot&gt;:I.Ch&lt;n&gt;Data</c>. Logix names
    /// the tag of a local module after its slot. Null when the template has no such member.
    /// </summary>
    public static string? For(ModuleTemplate template, string kind, int slot, int channel)
    {
        var output = kind is SignalKinds.DigitalOutput or SignalKinds.AnalogOutput;
        var members = output ? template.OutputMembers : template.InputMembers;
        var direction = output ? "O" : "I";
        if (members.Contains("Data"))
        {
            return string.Create(CultureInfo.InvariantCulture, $"Local:{slot}:{direction}.Data.{channel}");
        }
        var perChannel = string.Create(CultureInfo.InvariantCulture, $"Ch{channel}Data");
        return members.Contains(perChannel)
            ? string.Create(CultureInfo.InvariantCulture, $"Local:{slot}:{direction}.{perChannel}")
            : null;
    }
}

/// <summary>An alias tag: its name, the I/O it points at and its signal kind.</summary>
public sealed record TagAlias(string Name, string AliasFor, string Kind);

/// <summary>
/// Writes the partial-import L5X files of path 2 (one module per file, the tags, the controller
/// with its IP). The language model never writes L5X: this is the deterministic translation.
/// </summary>
public static partial class L5xWriter
{
    private const string Header = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>";
    private const string ExportOptions =
        "NoRawData L5KData DecoratedData Dependencies ForceProtectedEncoding AllProjDocTrans";

    public static string ModuleName(ModuleSpec module) =>
        string.Create(CultureInfo.InvariantCulture, $"{module.Kind}_Slot{module.Slot:00}");

    /// <summary>One module as a partial-import file for <c>Controller/Modules</c>.</summary>
    public static string ModuleImport(ModuleSpec module, ModuleTemplate template)
    {
        var name = ModuleName(module);
        var text = new StringBuilder();
        text.Append(CultureInfo.InvariantCulture, $"<Module Name=\"{Escape(name)}\" CatalogNumber=\"{Escape(template.Catalog)}\"");
        text.Append(CultureInfo.InvariantCulture, $" Vendor=\"{template.Vendor}\" ProductType=\"{template.ProductType}\"");
        text.Append(CultureInfo.InvariantCulture, $" ProductCode=\"{template.ProductCode}\" Major=\"{template.Major}\" Minor=\"{template.Minor}\"");
        text.Append(" ParentModule=\"Local\" ParentModPortId=\"1\" Inhibited=\"false\" MajorFault=\"false\">\n");
        text.Append("<EKey State=\"Disabled\"/>\n<Ports>\n");
        text.Append(CultureInfo.InvariantCulture, $"<Port Id=\"1\" Address=\"{module.Slot}\" Type=\"ICP\" Upstream=\"true\"/>\n");
        text.Append("</Ports>\n").Append(template.CommunicationsXml).Append("\n</Module>");
        return Wrap("Module", name, "Modules", text.ToString());
    }

    /// <summary>The alias tags as one partial-import file for <c>Controller/Tags</c>.</summary>
    public static string TagsImport(IReadOnlyList<TagAlias> aliases)
    {
        var tags = aliases.Select(alias =>
        {
            var analog = alias.Kind is SignalKinds.AnalogInput or SignalKinds.AnalogOutput;
            return $"<Tag Name=\"{Escape(alias.Name)}\" TagType=\"Alias\" Radix=\"{(analog ? "Float" : "Decimal")}\""
                 + $" AliasFor=\"{Escape(alias.AliasFor)}\" Constant=\"false\" ExternalAccess=\"Read/Write\"/>";
        });
        return Wrap("Tag", aliases.Count > 0 ? aliases[0].Name : "Tags", "Tags", string.Join("\n", tags));
    }

    /// <summary>One tag of the project, as it was exported, as a partial-import file for <c>Controller/Tags</c>.</summary>
    public static string TagImport(string name, XElement tag)
    {
        var copy = new XElement(tag);
        copy.SetAttributeValue("Use", null);
        return Wrap("Tag", name, "Tags", copy.ToString(SaveOptions.DisableFormatting));
    }

    /// <summary>
    /// The controller module the SDK created (it carries the identity and the minor revision of
    /// the installed firmware), with the IP on its Ethernet port, as a partial-import file.
    /// </summary>
    public static string ControllerImport(string exportedL5x, string ip)
    {
        var match = LocalModulePattern().Match(exportedL5x);
        if (!match.Success)
        {
            throw new InvalidDataException("The export has no module named Local.");
        }
        var local = XElement.Parse(match.Value, LoadOptions.PreserveWhitespace);
        var ethernet = local.Descendants("Port").FirstOrDefault(port => (string?)port.Attribute("Type") == "Ethernet")
            ?? throw new InvalidDataException("The controller module has no Ethernet port.");
        ethernet.SetAttributeValue("Address", ip);
        return Wrap("Module", "Local", "Modules", local.ToString(SaveOptions.DisableFormatting));
    }

    private static string Wrap(string targetType, string targetName, string container, string content) =>
        $"{Header}\n"
        + $"<RSLogix5000Content SchemaRevision=\"1.0\" SoftwareRevision=\"38.01\" TargetName=\"{Escape(targetName)}\""
        + $" TargetType=\"{targetType}\" ContainsContext=\"true\" ExportOptions=\"{ExportOptions}\">\n"
        + "<Controller Use=\"Context\" Name=\"Contexto\">\n"
        + $"<{container} Use=\"Context\">\n{content}\n</{container}>\n"
        + "</Controller>\n</RSLogix5000Content>\n";

    private static string Escape(string value) => SecurityElement.Escape(value) ?? "";

    [GeneratedRegex("<Module [^>]*Name=\"Local\"[^>]*>.*?</Module>", RegexOptions.Singleline)]
    private static partial Regex LocalModulePattern();
}
