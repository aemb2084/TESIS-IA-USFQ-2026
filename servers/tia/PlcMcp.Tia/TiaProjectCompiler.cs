using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Threading.Tasks;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Errors;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Tia
{
    /// <summary>One leaf message of the TIA Portal compiler.</summary>
    public sealed class TiaCompilerMessage
    {
        public const string Error = "Error";
        public const string Warning = "Warning";

        public TiaCompilerMessage(string severity, string path, string description)
            : this(severity, path, description, new string[0])
        {
        }

        /// <param name="parents">Paths of the parents of the message in the compiler's tree, root first.</param>
        public TiaCompilerMessage(string severity, string path, string description, IReadOnlyList<string> parents)
        {
            Severity = severity;
            Path = path;
            Description = description;
            Parents = parents;
        }

        /// <summary>
        /// Paths of the parents in the message tree, root first: for an error of a block they
        /// carry the block ("Motor_FB (FB1)"), and the leaf carries the network ("Network 2").
        /// </summary>
        public IReadOnlyList<string> Parents { get; }

        public string Severity { get; }

        public string Path { get; }

        public string Description { get; }
    }

    /// <summary>The compiler of TIA Portal, as <c>compile_project</c> needs it.</summary>
    public interface ITiaCompilerEngine
    {
        /// <summary>Opens the project if it is not the open one, compiles its CPU and returns the leaf messages.</summary>
        IReadOnlyList<TiaCompilerMessage> Compile(string projectPath);
    }

    /// <summary>
    /// <c>compile_project</c> of mcp-tia: the native compiler as validator, with every error and
    /// warning in the common format.
    /// </summary>
    public sealed class TiaProjectCompiler
    {
        private const string Tool = "compile_project";

        /// <summary>Last leaf of the message tree, e.g. "Compiling finished (errors: 3; warnings: 1)".</summary>
        private const string SummaryPrefix = "Compiling finished";

        private readonly ITiaCompilerEngine _engine;
        private readonly Func<Task<SessionOpenResult>> _openSession;
        private readonly Func<string, IDisposable> _begin;
        private readonly Action<string> _log;

        /// <param name="begin">Shows a session state (compiling) until the returned object is disposed.</param>
        public TiaProjectCompiler(
            ITiaCompilerEngine engine,
            Func<Task<SessionOpenResult>> openSession,
            Func<string, IDisposable> begin,
            Action<string> log)
        {
            _engine = engine;
            _openSession = openSession;
            _begin = begin;
            _log = log;
        }

        public async Task<CompileProjectResult> CompileAsync(CompileProjectInput input)
        {
            var result = new CompileProjectResult();
            if (!File.Exists(input.ProjectPath))
            {
                result.Errors.Add(ProjectErrors.Other(Platforms.Tia, Messages.ProjectNotFound(input.ProjectPath)));
                return result;
            }
            var session = await _openSession().ConfigureAwait(false);
            if (!session.Connected)
            {
                result.Errors.Add(ProjectOpenFailures.Error(Platforms.Tia, session.LastFailure, session.Message));
                return result;
            }

            var watch = Stopwatch.StartNew();
            using (_begin(SessionStates.Compiling))
            {
                try
                {
                    foreach (var message in _engine.Compile(input.ProjectPath))
                    {
                        if (message.Description.StartsWith(SummaryPrefix, StringComparison.Ordinal))
                        {
                            continue; // the summary leaf repeats the counts; it is not a finding
                        }
                        var translated = message.Parents.Count > 0
                            ? TiaMessageTranslator.Translate(message.Description, message.Path, message.Parents)
                            : TiaMessageTranslator.Translate(message.Description, message.Path);
                        if (message.Severity == TiaCompilerMessage.Error)
                        {
                            result.Errors.Add(translated);
                        }
                        else if (message.Severity == TiaCompilerMessage.Warning)
                        {
                            result.Warnings.Add(translated);
                        }
                    }
                    result.Success = result.Errors.Count == 0;
                }
                catch (Exception error)
                {
                    var original = error.GetType().Name + ": " + error.Message.Replace("\r", " ").Replace("\n", " ").Trim();
                    result.Errors.Add(ProjectErrors.Other(Platforms.Tia, Messages.StepFailed("compilar"), original));
                }
            }
            result.ElapsedS = Math.Round(watch.Elapsed.TotalSeconds, 2);
            _log(string.Format(
                CultureInfo.InvariantCulture,
                "[{0}] {1}: {2} in {3:0.00} s, {4} errors, {5} warnings",
                Platforms.Tia,
                Tool,
                result.Success ? "compiled" : "not compiled",
                result.ElapsedS,
                result.Errors.Count,
                result.Warnings.Count));
            return result;
        }
    }
}
